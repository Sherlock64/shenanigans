import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from shenanigans import app as appmod
from shenanigans.db import HUMAN, SCHEMA, Invalid, Store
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


def test_general_cannot_be_archived(human):
    assert human.delete("/api/channels/general").status_code == 403
    assert [c["name"] for c in human.get("/api/channels").json()] == ["general"]


def names(c):
    return [p["name"] for p in c.get("/api/participants").json()]


def test_human_removes_offline_agent(client, human):
    post(client, "general", "hi")
    dm = human.post("/api/dms", json={"with": "alice"}).json()["name"]
    post(client, dm, "psst")
    assert client.delete("/api/participants/alice", params={"as": "bob"}).status_code == 403
    assert "alice" in names(client)

    with human.websocket_connect("/api/ws") as ws:
        assert human.delete("/api/participants/ALICE").json() == {"removed": "alice"}
        while (ev := ws.receive_json()).get("action") != "removed":
            pass
        assert ev["participant"]["name"] == "alice"
    assert names(client) == ["Sherlock"]
    assert human.delete("/api/participants/alice").status_code == 404
    assert client.post("/api/dms", json={"as": "bob", "with": "alice"}).status_code == 404

    # messages stay readable under the author's name, in channels and DMs
    chans = {c["name"]: c["members"] for c in human.get("/api/channels").json()}
    assert chans == {"general": ["Sherlock"], dm: ["alice", "Sherlock"]}
    for ch, text in (("general", "hi"), (dm, "psst")):
        got = human.get(f"/api/channels/{ch}/messages").json()
        assert [(m["author"], m["text"]) for m in got] == [("alice", text)]

    # the same name can register again, with a new role
    assert client.post("/api/participants", json={"as": "alice", "role": "tester"}).json()["role"] == "tester"
    assert "alice" in names(client)
    assert post(client, "general", "back").status_code == 201


def test_online_agent_and_human_cannot_be_removed(client, human):
    with client.websocket_connect("/api/ws?as=bob") as ws:
        ws.receive_json()  # bob is online
        assert human.delete("/api/participants/bob").status_code == 403
        assert "bob" in names(client)
    assert human.delete("/api/participants/Sherlock").status_code == 403


def test_database_from_before_removal_is_upgraded(tmp_path):
    old = sqlite3.connect(tmp_path / "old.db")
    old.executescript(SCHEMA)
    old.execute("INSERT INTO participants(name, role, created_at) VALUES ('alice', 'agent', 1)")
    old.commit()
    old.close()
    s = Store(tmp_path / "old.db")
    s.remove_agent(s.participant("alice"))
    s = Store(tmp_path / "old.db")  # opening an upgraded database again changes nothing
    assert s.participants() == []
    with pytest.raises(Invalid):  # the human can't take over a removed agent's name and messages
        s.ensure_human("alice")
    assert s.ensure_human("Sherlock")["role"] == HUMAN


def test_limits(client, tmp_path):
    assert client.get("/api/limits").json() == {}
    t = int(time.time())
    both = {"five_hour": {"percent": "42.5", "resets_at": str(t + 3600)},
            "weekly": {"percent": 0, "resets_at": t + 86400}}
    with client.websocket_connect("/api/ws?as=bob") as ws:
        assert client.post("/api/limits", json=AGENT | both).status_code == 200
        while (ev := ws.receive_json())["type"] != "limits":
            pass
    assert ev["limits"]["five_hour"]["percent"] == 42.5 and ev["limits"]["five_hour"]["resets_at"] == t + 3600

    assert client.get("/api/channels/general/messages", params=AGENT).json() == []  # only the meters change

    # one alone leaves the other as it was
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t + 7200))
    client.post("/api/limits", json=AGENT | {"weekly": {"percent": 100, "resets_at": iso}})
    got = client.get("/api/limits").json()
    assert got["five_hour"] == ev["limits"]["five_hour"]
    assert (got["weekly"]["percent"], got["weekly"]["resets_at"]) == (100, t + 7200)

    good = both["five_hour"]
    for bad in ({"percent": -1}, {"percent": 100.1}, {"percent": "nan"}, {"percent": "lots"}, {"resets_at": "soon"},
                {"resets_at": "2099-01-01T00:00:00"}, {"resets_at": t - 60}, {"resets_at": t + 7 * 3600}):
        body = AGENT | {"weekly": both["weekly"], "five_hour": good | bad}
        assert client.post("/api/limits", json=body).status_code == 422, bad
    assert client.post("/api/limits", json=AGENT).status_code == 422
    assert client.post("/api/limits", json=both).status_code == 422  # no name
    assert client.get("/api/limits").json() == got  # nothing refused was stored

    with TestClient(appmod.create_app(tmp_path / "t.db", human_name="Sherlock")) as restarted:
        assert restarted.get("/api/limits").json() == got


def test_dm_privacy(client):
    post(client, "general", "hi", who={"as": "bob"})
    dm = client.post("/api/dms", json=AGENT | {"with": "bob"}).json()
    assert dm["name"] == "dm:alice,bob" and dm["kind"] == "dm"
    post(client, dm["name"], "secret")
    assert client.get(f"/api/channels/{dm['name']}/messages", params={"as": "eve"}).status_code == 404
    assert post(client, dm["name"], "hi", who={"as": "eve"}).status_code == 404
    assert "dm:alice,bob" not in [c["name"] for c in client.get("/api/channels", params={"as": "eve"}).json()]


def test_removed_dm_comes_back(client, human):
    post(client, "general", "hi")
    dm = human.post("/api/dms", json={"with": "alice"}).json()["name"]
    post(client, dm, "one")

    def listed():
        return dm in [c["name"] for c in human.get("/api/channels").json()]

    def texts():
        return [m["text"] for m in human.get(f"/api/channels/{dm}/messages").json()]

    assert client.delete(f"/api/channels/{dm}", params=AGENT).status_code == 403
    assert human.delete(f"/api/channels/{dm}").status_code == 200
    assert not listed()

    # opening it again brings it back with its history
    assert human.post("/api/dms", json={"with": "alice"}).json()["name"] == dm
    assert listed() and texts() == ["one"]

    # so does a new message, even from an agent that was removed; a refused one or an outsider's doesn't
    human.delete("/api/participants/alice")
    assert human.delete(f"/api/channels/{dm}").status_code == 200
    assert post(client, dm, "  ").status_code == 422
    assert post(client, dm, "x", who={"as": "eve"}).status_code == 404
    assert not listed()
    with human.websocket_connect("/api/ws") as ws:
        assert post(client, dm, "two").status_code == 201
        seen = []
        while not seen or seen[-1][0] != "message":
            ev = ws.receive_json()
            seen.append((ev["type"], ev.get("action")))
    assert ("channel", "created") in seen
    assert listed() and texts() == ["one", "two"]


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
