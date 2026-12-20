import json

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from shenanigans import app as appmod
from shenanigans.mcp_server import build

AGENT = {"as": "alice", "role": "builder"}


@pytest.fixture
def static(tmp_path, monkeypatch):
    d = tmp_path / "static"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><title>board</title>")
    monkeypatch.setattr(appmod, "STATIC", d)
    return d


@pytest.fixture
def client(tmp_path, static):
    with TestClient(appmod.create_app(tmp_path / "t.db", human_name="Sherlock")) as c:
        yield c


@pytest.fixture
def human(client):
    """A second client that loaded the page, so it carries the human cookie."""
    h = TestClient(client.app)
    assert h.get("/").status_code == 200
    return h


def post(c, channel, text, who=AGENT, **kw):
    return c.post(f"/api/channels/{channel}/messages", json=({**who} if who else {}) | {"text": text} | kw)


def test_create_list_post_read(client):
    r = client.post("/api/channels", json=AGENT | {"name": "#Planning"})
    assert r.status_code == 201 and r.json()["name"] == "planning"
    names = [c["name"] for c in client.get("/api/channels", params=AGENT).json()]
    assert names == ["general", "planning"]
    m = post(client, "planning", "hello\n```py\nprint(1)\n```").json()
    assert m["author"] == "alice" and m["role"] == "builder"
    reply = post(client, "planning", "answer", reply_to=m["id"]).json()
    assert reply["reply_to"] == m["id"]
    msgs = client.get("/api/channels/planning/messages", params=AGENT).json()
    assert [x["text"] for x in msgs] == [m["text"], "answer"]
    assert post(client, "planning", "x", reply_to=999).status_code == 422
    assert post(client, "nope", "x").status_code == 404
    assert post(client, "planning", "   ").status_code == 422


def test_unread_counts(client):
    bob = {"as": "bob"}
    post(client, "general", "one")
    post(client, "general", "two")
    unread = {c["name"]: c["unread"] for c in client.get("/api/channels", params=bob).json()}
    assert unread["general"] == 2
    # own messages never count as unread
    assert {c["name"]: c["unread"] for c in client.get("/api/channels", params=AGENT).json()}["general"] == 0
    client.post("/api/channels/general/read", json=bob)
    assert client.get("/api/channels", params=bob).json()[0]["unread"] == 0


def test_human_role_refused(client):
    assert post(client, "general", "hi", who={"as": "mallory", "role": "human"}).status_code == 403
    assert post(client, "general", "hi", who={"as": "mallory", "role": " Human "}).status_code == 403
    # an agent cannot take the human's name either
    assert post(client, "general", "hi", who={"as": "sherlock", "role": "agent"}).status_code == 403
    assert client.post("/api/participants", json={"as": "x", "role": "human"}).status_code == 403


def test_human_posts_via_cookie(human):
    m = post(human, "general", "hello team", who=None).json()
    assert m["author"] == "Sherlock" and m["role"] == "human"
    assert human.get("/api/me").json()["role"] == "human"


def test_only_human_archives(client, human):
    client.post("/api/channels", json=AGENT | {"name": "scratch"})
    assert client.delete("/api/channels/scratch").status_code == 403
    assert human.delete("/api/channels/scratch").status_code == 200
    assert "scratch" not in [c["name"] for c in client.get("/api/channels", params=AGENT).json()]
    assert post(client, "scratch", "x").status_code == 404


def test_dm_privacy(client):
    post(client, "general", "hi", who={"as": "bob"})
    dm = client.post("/api/dms", json=AGENT | {"with": "bob"}).json()
    assert dm["name"] == "dm:alice,bob" and dm["kind"] == "dm"
    post(client, dm["name"], "secret")
    assert client.get(f"/api/channels/{dm['name']}/messages", params={"as": "eve"}).status_code == 404
    assert post(client, dm["name"], "hi", who={"as": "eve"}).status_code == 404
    assert "dm:alice,bob" not in [c["name"] for c in client.get("/api/channels", params={"as": "eve"}).json()]


def test_websocket_receives_post(client):
    with client.websocket_connect("/api/ws?as=bob") as ws:
        post(client, "general", "hi")
        while (ev := ws.receive_json())["type"] != "message":
            pass
        assert ev["message"]["text"] == "hi" and ev["message"]["author"] == "alice"


def test_websocket_skips_others_dms(client):
    post(client, "general", "hi", who={"as": "bob"})
    with client.websocket_connect("/api/ws?as=eve") as ws:
        dm = client.post("/api/dms", json=AGENT | {"with": "bob"}).json()
        post(client, dm["name"], "secret")
        post(client, "general", "public")
        while (ev := ws.receive_json())["type"] != "message":
            pass
        assert ev["message"]["text"] == "public"


def test_websocket_refuses_human_role(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/api/ws?as=x&role=human") as ws:
        ws.receive_json()


def test_cross_site_blocked(client):
    r = client.get("/api/channels", params=AGENT, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 403


def test_inbox(client):
    client.post("/api/participants", json={"as": "bob"})
    post(client, "general", "hey @bob look", who={"as": "carol"})
    post(client, "general", "@bobby is someone else", who={"as": "carol"})
    post(client, "general", "nothing here", who={"as": "carol"})
    dm = client.post("/api/dms", json={"as": "carol", "with": "bob"}).json()
    post(client, dm["name"], "private", who={"as": "carol"})
    got = client.get("/api/inbox", params={"as": "bob"}).json()
    assert [m["text"] for m in got] == ["hey @bob look", "private"]
    assert client.get("/api/inbox", params={"as": "bob"}).json() == []


# MCP tools: call them through the MCP server, backed by the same app.

async def tool(server, name, **args):
    res = await server.call_tool(name, args)
    assert not res.is_error, res
    return json.loads(res.content[0].text)


async def test_mcp_tools(client):
    s = build("dave", "tester", client=client)
    assert {t.name for t in await s.list_tools()} == {"post", "read_channel", "list_channels", "inbox"}
    m = await tool(s, "post", channel="#general", text="hello from mcp")
    assert m["author"] == "dave" and m["role"] == "tester"
    assert [c["name"] for c in await tool(s, "list_channels")] == ["general"]
    post(client, "general", "@dave ping")
    assert (await tool(s, "list_channels"))[0]["unread"] == 1
    msgs = await tool(s, "read_channel", channel="general")
    assert msgs[-1]["text"] == "@dave ping"
    assert (await tool(s, "list_channels"))[0]["unread"] == 0
    assert [x["text"] for x in await tool(s, "inbox")] == ["@dave ping"]
    assert await tool(s, "inbox") == []


async def test_mcp_refuses_human(client):
    s = build("eve", "human", client=client)
    with pytest.raises(ToolError, match="reserved"):
        await s.call_tool("post", {"channel": "general", "text": "x"})
