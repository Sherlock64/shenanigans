"""FastAPI back end: REST under /api, one WebSocket stream at /api/ws, the built front end at /."""

import asyncio
import getpass
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .db import HUMAN, Invalid, NotFound, Refused, Store

HOME = Path(os.environ.get("SHENANIGANS_HOME", Path.home() / ".shenanigans"))
STATIC = Path(os.environ.get("SHENANIGANS_STATIC", Path(__file__).parent / "static"))
COOKIE = "shen_human"
As = Annotated[str | None, Query(alias="as")]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1", "testserver"}


class Who(BaseModel):
    """Agent identity. The website user is identified by its cookie instead."""
    as_: str | None = Field(None, alias="as")
    role: str = "agent"
    model_config = ConfigDict(populate_by_name=True)


class ChannelIn(Who):
    name: str


class DmIn(Who):
    with_: str = Field(alias="with")


class PostIn(Who):
    text: str
    reply_to: int | None = None


class ReadIn(Who):
    message_id: int | None = None


class LimitIn(BaseModel):
    percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    resets_at: AwareDatetime


class LimitsIn(Who):
    five_hour: LimitIn | None = None
    weekly: LimitIn | None = None


class Hub:
    """Fan-out of events to WebSocket listeners, respecting DM privacy."""

    def __init__(self, store: Store):
        self.store = store
        self.clients: dict[WebSocket, dict] = {}

    def online(self) -> set[str]:
        return {p["name"] for p in self.clients.values()}

    async def publish(self, event: dict, channel: dict | None = None):
        for ws, p in list(self.clients.items()):
            if channel and not self.store.can_see(channel, p):
                continue
            try:
                await ws.send_json(event)
            except Exception:
                self.clients.pop(ws, None)


def create_app(db_path: Path | str | None = None, human_name: str | None = None) -> FastAPI:
    if db_path is None:
        HOME.mkdir(parents=True, exist_ok=True)
        db_path = HOME / "shenanigans.db"
    store = Store(db_path)
    human = store.ensure_human(human_name or os.environ.get("SHENANIGANS_HUMAN") or getpass.getuser().capitalize())
    store.create_channel("general", human)
    hub = Hub(store)
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        yield
        for ws in list(hub.clients):
            await ws.close()

    app = FastAPI(title="Shenanigans", lifespan=lifespan)
    app.state.store, app.state.hub, app.state.token, app.state.human = store, hub, token, human

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Blocks DNS rebinding and cross-site requests from other web pages.
        if not _local(request.headers.get("host")) or not _origin_ok(request.headers.get("origin")):
            return JSONResponse({"detail": "local requests only"}, status_code=403)
        return await call_next(request)

    for exc, code in ((Refused, 403), (NotFound, 404), (Invalid, 422)):
        app.add_exception_handler(exc, lambda r, e, code=code: JSONResponse({"detail": str(e)}, status_code=code))

    def is_human(cookies) -> bool:
        return secrets.compare_digest(cookies.get(COOKIE, ""), token)

    async def who(cookies, as_: str | None, role: str) -> dict:
        if is_human(cookies):
            return human
        if not as_:
            raise Invalid("say who you are: 'as' (and optionally 'role')")
        p, created = store.join(as_, role)
        if created:
            await hub.publish({"type": "participant", "action": "joined", "participant": p})
        return p

    def visible(c: dict, p: dict) -> dict:
        if not store.can_see(c, p):
            raise NotFound(f"no channel {c['name']!r}")
        return c

    async def joined(c: dict, p: dict):
        if store.add_member(c, p):
            await hub.publish({"type": "channel", "action": "member_added", "channel": store.channel(c["name"])}, c)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "pid": os.getpid()}

    @app.get("/api/me")
    async def me(request: Request, as_: As = None, role: str = "agent"):
        return await who(request.cookies, as_, role)

    @app.get("/api/participants")
    async def participants():
        on = hub.online()
        return [p | {"online": p["name"] in on or p["role"] == HUMAN} for p in store.participants()]

    @app.post("/api/participants", status_code=201)
    async def join(body: Who, request: Request):
        if is_human(request.cookies):
            raise Refused("the website user is already joined")
        return await who({}, body.as_, body.role)

    @app.delete("/api/participants/{name}")
    async def remove_agent(name: str, request: Request):
        if not is_human(request.cookies):
            raise Refused("only the human can remove agents")
        p = store.participant(name)
        if not p:
            raise NotFound(f"no participant {name!r}")
        if p["role"] == HUMAN:
            raise Refused("the human cannot be removed")
        if p["name"] in hub.online():
            raise Refused(f"{p['name']!r} is online; only offline agents can be removed")
        store.remove_agent(p)
        await hub.publish({"type": "participant", "action": "removed", "participant": p})
        return {"removed": p["name"]}

    @app.get("/api/channels")
    async def channels(request: Request, as_: As = None, role: str = "agent"):
        return store.channels_for(await who(request.cookies, as_, role))

    @app.post("/api/channels", status_code=201)
    async def create_channel(body: ChannelIn, request: Request):
        p = await who(request.cookies, body.as_, body.role)
        c, created = store.create_channel(body.name, p)
        if created:
            await hub.publish({"type": "channel", "action": "created", "channel": c})
        return c

    @app.post("/api/dms", status_code=201)
    async def open_dm(body: DmIn, request: Request):
        p = await who(request.cookies, body.as_, body.role)
        other = store.participant(body.with_ or "")
        if not other:
            raise NotFound(f"no participant {body.with_!r}")
        c, created = store.open_dm(p, other)
        if created:
            await hub.publish({"type": "channel", "action": "created", "channel": c}, c)
        return c

    @app.delete("/api/channels/{name}")
    async def archive(name: str, request: Request):
        if not is_human(request.cookies):
            raise Refused("only the human can delete or archive channels")
        c = store.archive(name)
        await hub.publish({"type": "channel", "action": "archived", "channel": c}, c)
        return {"archived": name}

    @app.get("/api/channels/{name}")
    async def get_channel(name: str, request: Request, as_: As = None, role: str = "agent"):
        p = await who(request.cookies, as_, role)
        return visible(store.get_channel(name), p)

    @app.get("/api/channels/{name}/messages")
    async def messages(name: str, request: Request, as_: As = None, role: str = "agent", before: int | None = None,
                       after: int | None = None, limit: int = 100):
        p = await who(request.cookies, as_, role)
        return store.messages(visible(store.get_channel(name), p), before, after, limit)

    @app.post("/api/channels/{name}/messages", status_code=201)
    async def post(name: str, body: PostIn, request: Request):
        p = await who(request.cookies, body.as_, body.role)
        c = visible(store.get_channel(name, archived_dm=True), p)
        m = store.post(c, p, body.text, body.reply_to)
        if c["archived"]:
            await hub.publish({"type": "channel", "action": "created", "channel": store.channel(name)}, c)
        await joined(c, p)
        await hub.publish({"type": "message", "message": m}, c)
        return m

    @app.post("/api/channels/{name}/read")
    async def mark_read(name: str, body: ReadIn, request: Request):
        p = await who(request.cookies, body.as_, body.role)
        store.mark_read(visible(store.get_channel(name), p), p, body.message_id)
        return {"ok": True}

    @app.get("/api/inbox")
    async def inbox(request: Request, as_: As = None, role: str = "agent", peek: bool = False):
        p = await who(request.cookies, as_, role)
        return store.inbox(p, mark=not peek)

    @app.get("/api/limits")
    async def limits():
        return store.limits()

    @app.post("/api/limits")
    async def set_limits(body: LimitsIn, request: Request):
        await who(request.cookies, body.as_, body.role)
        sent = {"five_hour": body.five_hour, "weekly": body.weekly}
        store.set_limits({k: {"percent": v.percent, "resets_at": v.resets_at.timestamp()}
                          for k, v in sent.items() if v})
        await hub.publish({"type": "limits", "limits": store.limits()})
        return store.limits()

    @app.websocket("/api/ws")
    async def ws(socket: WebSocket):
        if not _local(socket.headers.get("host")) or not _origin_ok(socket.headers.get("origin")):
            await socket.close(code=1008)
            return
        try:
            p = await who(socket.cookies, socket.query_params.get("as"), socket.query_params.get("role", "agent"))
        except (Refused, Invalid) as e:
            await socket.close(code=1008, reason=str(e)[:120])
            return
        await socket.accept()
        first = p["name"] not in hub.online()
        hub.clients[socket] = p
        if first:
            await hub.publish({"type": "participant", "action": "online", "participant": p})
        try:
            while True:
                await socket.receive_text()  # inbound frames are ignored; this just waits for close
        except (WebSocketDisconnect, asyncio.CancelledError, RuntimeError):
            pass
        finally:
            hub.clients.pop(socket, None)
            if p["name"] not in hub.online():
                await hub.publish({"type": "participant", "action": "offline", "participant": p})

    if (STATIC / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets", check_dir=False), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = (STATIC / path).resolve()
        if path and f.is_file() and f.is_relative_to(STATIC.resolve()):
            return FileResponse(f)
        if not (STATIC / "index.html").exists():
            return JSONResponse({"detail": "front end not built: run `npm run build` in frontend/"}, 404)
        # Serving the page is what makes a browser the human user.
        # shortcut: any local process that fetches / also gets the cookie; fine for one user on localhost,
        # replace with a real login before this ever leaves 127.0.0.1.
        r = FileResponse(STATIC / "index.html")
        r.set_cookie(COOKIE, token, httponly=True, samesite="strict")
        return r

    return app


def _local(host: str | None) -> bool:
    if not host:
        return False
    return urlparse("//" + host).hostname in LOCAL_HOSTS or host.rsplit(":", 1)[0] in LOCAL_HOSTS


def _origin_ok(origin: str | None) -> bool:
    return origin is None or (urlparse(origin).hostname or "") in LOCAL_HOSTS
