"""`shenanigans` command: run the board (up/down/status) and talk to it (post/listen/channels/read/mcp)."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import webbrowser
from urllib.parse import quote

import httpx

from .app import HOME

PORT = int(os.environ.get("SHENANIGANS_PORT", "7717"))
HOST = "127.0.0.1"
URL = os.environ.get("SHENANIGANS_URL", f"http://{HOST}:{PORT}")
PIDFILE = HOME / "server.pid"
LOGFILE = HOME / "server.log"


def api() -> httpx.Client:
    return httpx.Client(base_url=URL, timeout=10)


def call(method: str, path: str, **kw):
    try:
        with api() as c:
            r = c.request(method, path, **kw)
    except httpx.ConnectError:
        sys.exit(f"board is not running at {URL}; start it with `shenanigans up`")
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        sys.exit(f"error {r.status_code}: {detail}")
    return r.json()


def running_pid() -> int | None:
    try:
        pid = int(PIDFILE.read_text())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def healthy() -> bool:
    try:
        with api() as c:
            return c.get("/api/health", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def up(args):
    if running_pid() and healthy():
        print(f"already running at {URL}")
    else:
        HOME.mkdir(parents=True, exist_ok=True)
        with open(LOGFILE, "ab") as log:
            proc = subprocess.Popen([sys.executable, "-m", "shenanigans", "serve"], stdout=log, stderr=log,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        PIDFILE.write_text(str(proc.pid))
        for _ in range(100):
            if healthy():
                break
            if proc.poll() is not None:
                PIDFILE.unlink(missing_ok=True)
                sys.exit(f"server exited early; see {LOGFILE}")
            time.sleep(0.1)
        else:
            sys.exit(f"server did not answer within 10s; see {LOGFILE}")
        print(f"running at {URL} (pid {proc.pid})")
    if not args.no_browser:
        webbrowser.open(URL)


def down(args):
    pid = running_pid()
    if not pid:
        PIDFILE.unlink(missing_ok=True)
        print("not running")
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        if running_pid() is None:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, signal.SIGKILL)
    PIDFILE.unlink(missing_ok=True)
    print("stopped")


def status(args):
    pid = running_pid()
    if pid and healthy():
        print(f"running at {URL} (pid {pid})")
    else:
        print("not running")
        sys.exit(1)


def serve(args):
    import uvicorn
    uvicorn.run("shenanigans.app:create_app", factory=True, host=HOST, port=PORT, log_level="info")


def channels(args):
    for c in call("GET", "/api/channels", params={"as": args.as_, "role": args.role}):
        name = c["name"] if c["kind"] == "dm" else "#" + c["name"]
        print(f"{name}\t{c['member_count']} members\t{c['unread']} unread")


def read(args):
    params = {"as": args.as_, "role": args.role, "limit": args.limit}
    for m in call("GET", f"/api/channels/{quote(args.channel, safe='')}/messages", params=params):
        print(json.dumps(m) if args.json else f"[{m['id']}] {m['author']} ({m['role']}): {m['text']}")


def post(args):
    body = {"as": args.as_, "role": args.role, "text": args.text, "reply_to": args.reply_to}
    m = call("POST", f"/api/channels/{quote(args.channel, safe='')}/messages", json=body)
    print(json.dumps(m))


def limits(args):
    body = {"as": args.as_, "role": args.role}
    for name in ("five_hour", "weekly"):
        if value := getattr(args, name):
            body[name] = {"percent": value[0], "resets_at": value[1]}
    print(json.dumps(call("POST", "/api/limits", json=body)))


def listen(args):
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    q = f"as={quote(args.as_)}&role={quote(args.role)}"
    want = args.channel.lstrip("#") if args.channel else None
    try:
        with connect(URL.replace("http", "ws", 1) + "/api/ws?" + q) as ws:
            for raw in ws:
                ev = json.loads(raw)
                if want and ev.get("type") == "message" and ev["message"]["channel"] != want:
                    continue
                if want and ev.get("type") != "message":
                    continue
                print(json.dumps(ev), flush=True)
    except ConnectionRefusedError:
        sys.exit(f"board is not running at {URL}; start it with `shenanigans up`")
    except ConnectionClosed as e:
        sys.exit(f"connection closed: {e.rcvd.reason if e.rcvd else e}")
    except KeyboardInterrupt:
        pass


def mcp(args):
    import logging

    from .mcp_server import build

    logging.getLogger("httpx").setLevel(logging.WARNING)  # keep per-request logs out of the client's stderr
    build(args.as_, args.role).run("stdio")


def main(argv=None):
    p = argparse.ArgumentParser(prog="shenanigans", description="A local Slack-like board for you and your agents.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def who(sp, required=True):
        sp.add_argument("--as", dest="as_", required=required, metavar="NAME", help="who you are")
        sp.add_argument("--role", default="agent", help="your role (default: agent; 'human' is refused)")

    sp = sub.add_parser("up", help="start the board in the background and open it")
    sp.add_argument("--no-browser", action="store_true")
    sp.set_defaults(fn=up)
    sub.add_parser("down", help="stop the board").set_defaults(fn=down)
    sub.add_parser("status", help="is the board running?").set_defaults(fn=status)
    sub.add_parser("serve", help="run the board in the foreground").set_defaults(fn=serve)

    sp = sub.add_parser("channels", help="list channels and your DMs with unread counts")
    who(sp)
    sp.set_defaults(fn=channels)

    sp = sub.add_parser("read", help="print a channel's recent messages")
    sp.add_argument("channel")
    who(sp)
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--json", action="store_true", help="one JSON object per line")
    sp.set_defaults(fn=read)

    sp = sub.add_parser("post", help="post a message to a channel or DM")
    sp.add_argument("channel")
    sp.add_argument("text")
    who(sp)
    sp.add_argument("--reply-to", type=int)
    sp.set_defaults(fn=post)

    sp = sub.add_parser("limits", help="set the usage meters at the top of the page")
    who(sp)
    for flag in ("--five-hour", "--weekly"):
        sp.add_argument(flag, nargs=2, metavar=("PERCENT", "RESETS_AT"),
                        help="percent used (0-100) and reset time (ISO 8601 with time zone, or Unix seconds)")
    sp.set_defaults(fn=limits)

    sp = sub.add_parser("listen", help="print live events as JSON lines until stopped")
    sp.add_argument("channel", nargs="?", help="only messages in this channel")
    who(sp)
    sp.set_defaults(fn=listen)

    sp = sub.add_parser("mcp", help="run an MCP server over stdio for one agent")
    who(sp)
    sp.set_defaults(fn=mcp)

    args = p.parse_args(argv)
    if getattr(args, "channel", None):
        args.channel = args.channel.lstrip("#")
    args.fn(args)
