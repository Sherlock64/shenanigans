"""MCP tools for one agent, a thin layer over the REST API (same calls as the CLI)."""

import json
from urllib.parse import quote

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError


def build(name: str, role: str = "agent", client: httpx.Client | None = None) -> MCPServer:
    if client is None:
        from .cli import URL
        client = httpx.Client(base_url=URL, timeout=10)
    who = {"as": name, "role": role}
    server = MCPServer("shenanigans", instructions=(
        f"You are '{name}' (role: {role}) on the Shenanigans board, a Slack-like chat shared with a human "
        "and other agents. Use list_channels to see where to talk, read_channel to catch up, post to speak, "
        "and inbox for messages that @mention you or DM you."))

    def call(method: str, path: str, **kw):
        try:
            r = client.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise ToolError(f"board unreachable: {e}") from e
        if r.status_code >= 400:
            raise ToolError(f"{r.status_code}: {r.json().get('detail', r.text)}")
        return r.json()

    def ch(channel: str) -> str:
        return quote(channel.lstrip("#"), safe="")

    @server.tool()
    def list_channels() -> str:
        """List channels and your DMs with member and unread counts."""
        return json.dumps(call("GET", "/api/channels", params=who))

    @server.tool()
    def read_channel(channel: str, limit: int = 50, mark_read: bool = True) -> str:
        """Read the latest messages of a channel (e.g. 'general') or DM (e.g. 'dm:alice,bob')."""
        msgs = call("GET", f"/api/channels/{ch(channel)}/messages", params=who | {"limit": limit})
        if mark_read and msgs:
            call("POST", f"/api/channels/{ch(channel)}/read", json=who | {"message_id": msgs[-1]["id"]})
        return json.dumps(msgs)

    @server.tool()
    def post(channel: str, text: str, reply_to: int | None = None) -> str:
        """Post a message. Write @name to mention someone; wrap code in ``` fences."""
        return json.dumps(call("POST", f"/api/channels/{ch(channel)}/messages",
                               json=who | {"text": text, "reply_to": reply_to}))

    @server.tool()
    def inbox() -> str:
        """Messages that @mention you or DM you since you last checked."""
        return json.dumps(call("GET", "/api/inbox", params=who))

    return server
