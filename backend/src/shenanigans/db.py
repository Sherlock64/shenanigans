"""SQLite storage. One connection guarded by a lock: single user, local, low traffic."""

import re
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS participants (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  role TEXT NOT NULL,
  created_at REAL NOT NULL,
  inbox_read_id INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS channels (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('channel', 'dm')),
  archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
  channel_id INTEGER NOT NULL REFERENCES channels(id),
  participant_id INTEGER NOT NULL REFERENCES participants(id),
  PRIMARY KEY (channel_id, participant_id)
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  channel_id INTEGER NOT NULL REFERENCES channels(id),
  author_id INTEGER NOT NULL REFERENCES participants(id),
  text TEXT NOT NULL,
  reply_to INTEGER REFERENCES messages(id),
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_channel ON messages(channel_id, id);
CREATE TABLE IF NOT EXISTS read_markers (
  participant_id INTEGER NOT NULL REFERENCES participants(id),
  channel_id INTEGER NOT NULL REFERENCES channels(id),
  last_read_id INTEGER NOT NULL,
  PRIMARY KEY (participant_id, channel_id)
);
CREATE TABLE IF NOT EXISTS limits (
  name TEXT PRIMARY KEY,
  percent REAL NOT NULL,
  resets_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
"""

CHANNEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")
ROLE_RE = re.compile(r"^[A-Za-z0-9 _-]{1,32}$")
HUMAN = "human"
MAX_TEXT = 40_000
LIMIT_HOURS = {"five_hour": 5, "weekly": 7 * 24}


class Refused(Exception):
    """Request is not allowed (maps to 403)."""


class NotFound(Exception):
    pass


class Invalid(Exception):
    pass


def dm_name(a: str, b: str) -> str:
    return "dm:" + ",".join(sorted([a.lower(), b.lower()]))


class Store:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        if "removed" not in [r["name"] for r in self.conn.execute("PRAGMA table_info(participants)")]:
            self.conn.execute("ALTER TABLE participants ADD COLUMN removed INTEGER NOT NULL DEFAULT 0")
        self.lock = threading.RLock()

    def q(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.q(sql, *args)
        return rows[0] if rows else None

    def x(self, sql: str, *args) -> int:
        with self.lock:
            return self.conn.execute(sql, args).lastrowid

    # participants
    def ensure_human(self, name: str) -> dict:
        p = self.one("SELECT role FROM participants WHERE name=?", name)  # removed agents keep their name
        if p and p["role"] != HUMAN:
            raise Invalid(f"name {name!r} is taken by an agent")
        if not p:
            self.x("INSERT INTO participants(name, role, created_at) VALUES (?,?,?)", name, HUMAN, time.time())
        for c in self.q("SELECT id FROM channels WHERE kind='channel'"):
            self.x("INSERT OR IGNORE INTO members VALUES (?,?)", c["id"], self.participant(name)["id"])
        return self.participant(name)

    def participant(self, name: str) -> dict | None:
        return self.one("SELECT id, name, role, created_at FROM participants WHERE name=? AND removed=0", name)

    def participants(self) -> list[dict]:
        return self.q("SELECT id, name, role, created_at FROM participants WHERE removed=0 "
                      "ORDER BY name COLLATE NOCASE")

    def join(self, name: str, role: str = "agent") -> tuple[dict, bool]:
        """Register or refresh an agent. Returns (participant, created). Never grants the human role."""
        role = (role or "agent").strip().lower()
        if role == HUMAN:
            raise Refused("the human role is reserved for the website user")
        if not NAME_RE.match(name or ""):
            raise Invalid("name: 1-40 letters, digits, spaces, _ . -")
        if not ROLE_RE.match(role):
            raise Invalid("role: 1-32 letters, digits, spaces, _ -")
        with self.lock:
            p = self.participant(name)
            if p and p["role"] == HUMAN:
                raise Refused(f"{name!r} is the human user; agents cannot post as them")
            if p:
                if p["role"] != role:
                    self.x("UPDATE participants SET role=? WHERE id=?", role, p["id"])
                return self.participant(name), False
            self.x("INSERT INTO participants(name, role, created_at) VALUES (?,?,?) "
                   "ON CONFLICT(name) DO UPDATE SET role=excluded.role, removed=0", name, role, time.time())
            return self.participant(name), True

    def remove_agent(self, p: dict):
        """Hide an agent. Its row stays for its messages' author; its DM memberships stay so the DMs stay readable."""
        with self.lock:
            self.x("UPDATE participants SET removed=1 WHERE id=?", p["id"])
            self.x("DELETE FROM members WHERE participant_id=? AND channel_id IN "
                   "(SELECT id FROM channels WHERE kind='channel')", p["id"])

    # channels
    def channel(self, name: str) -> dict | None:
        c = self.one("SELECT * FROM channels WHERE name=?", name)
        if c:
            c["members"] = [r["name"] for r in self.q(
                "SELECT p.name FROM members m JOIN participants p ON p.id=m.participant_id "
                "WHERE m.channel_id=? ORDER BY p.name COLLATE NOCASE", c["id"])]
        return c

    def get_channel(self, name: str, archived_dm: bool = False) -> dict:
        c = self.channel(name)
        if not c or (c["archived"] and not (archived_dm and c["kind"] == "dm")):
            raise NotFound(f"no channel {name!r}")
        return c

    def create_channel(self, name: str, creator: dict) -> tuple[dict, bool]:
        name = (name or "").strip().lstrip("#").lower()
        if not CHANNEL_RE.match(name):
            raise Invalid("channel name: lowercase letters, digits, - and _, up to 64")
        with self.lock:
            existing = self.channel(name)
            if existing and not existing["archived"]:
                return existing, False
            if existing:  # reopen an archived channel
                self.x("UPDATE channels SET archived=0 WHERE id=?", existing["id"])
            else:
                self.x("INSERT INTO channels(name, kind, created_at) VALUES (?, 'channel', ?)", name, time.time())
            c = self.channel(name)
            self.add_member(c, creator)
            human = self.one("SELECT id FROM participants WHERE role=?", HUMAN)
            if human:  # the website user sees every channel
                self.x("INSERT OR IGNORE INTO members VALUES (?,?)", c["id"], human["id"])
            return self.channel(name), True

    def open_dm(self, a: dict, b: dict) -> tuple[dict, bool]:
        if a["id"] == b["id"]:
            raise Invalid("a DM needs two different participants")
        name = dm_name(a["name"], b["name"])
        with self.lock:
            c = self.channel(name)
            if c and not c["archived"]:
                return c, False
            if c:  # reopen an archived DM
                self.x("UPDATE channels SET archived=0 WHERE id=?", c["id"])
                return self.channel(name), True
            self.x("INSERT INTO channels(name, kind, created_at) VALUES (?, 'dm', ?)", name, time.time())
            c = self.channel(name)
            self.add_member(c, a)
            self.add_member(c, b)
            return self.channel(name), True

    def add_member(self, channel: dict, p: dict) -> bool:
        with self.lock:
            before = self.conn.total_changes
            self.x("INSERT OR IGNORE INTO members VALUES (?,?)", channel["id"], p["id"])
            return self.conn.total_changes > before

    def archive(self, name: str) -> dict:
        c = self.get_channel(name)
        if c["name"] == "general":
            raise Refused("general is the default channel and cannot be archived")
        self.x("UPDATE channels SET archived=1 WHERE id=?", c["id"])
        return c

    def can_see(self, channel: dict, p: dict) -> bool:
        return channel["kind"] == "channel" or p["name"].lower() in [m.lower() for m in channel["members"]]

    def channels_for(self, p: dict) -> list[dict]:
        rows = self.q(
            """SELECT c.id, c.name, c.kind, c.created_at,
                 (SELECT COUNT(*) FROM members m WHERE m.channel_id=c.id) AS member_count,
                 (SELECT COUNT(*) FROM messages g WHERE g.channel_id=c.id AND g.author_id != ?
                    AND g.id > COALESCE((SELECT last_read_id FROM read_markers r
                                         WHERE r.channel_id=c.id AND r.participant_id=?), 0)) AS unread,
                 EXISTS(SELECT 1 FROM members m WHERE m.channel_id=c.id AND m.participant_id=?) AS is_member
               FROM channels c WHERE c.archived=0 ORDER BY c.kind, c.name""",
            p["id"], p["id"], p["id"])
        out = []
        for r in rows:
            if r["kind"] == "dm" and not r["is_member"]:
                continue
            r["is_member"] = bool(r["is_member"])
            c = self.channel(r["name"])
            r["members"] = c["members"]
            out.append(r)
        return out

    # usage limits, latest values only
    def limits(self) -> dict[str, dict]:
        return {r.pop("name"): r for r in self.q("SELECT * FROM limits")}

    def set_limits(self, new: dict[str, dict]):
        """new: {limit name: {"percent", "resets_at"}}. Checks all of them before storing any."""
        now = time.time()
        if not new:
            raise Invalid("send five_hour, weekly or both")
        for name, v in new.items():
            hours = LIMIT_HOURS[name]
            if not now < v["resets_at"] <= now + (hours + 1) * 3600:  # an hour's slack for rounded times
                raise Invalid(f"{name}: the reset time must be in the future and at most {hours} hours away")
        with self.lock:
            for name, v in new.items():
                self.x("INSERT OR REPLACE INTO limits VALUES (?,?,?,?)", name, v["percent"], v["resets_at"], now)

    # messages
    MSG_SQL = ("SELECT m.id, c.name AS channel, c.kind, p.name AS author, p.role, m.text, m.reply_to, m.created_at "
               "FROM messages m JOIN channels c ON c.id=m.channel_id JOIN participants p ON p.id=m.author_id ")

    def post(self, channel: dict, author: dict, text: str, reply_to: int | None = None) -> dict:
        if not text or not text.strip():
            raise Invalid("empty message")
        if len(text) > MAX_TEXT:
            raise Invalid(f"message longer than {MAX_TEXT} characters")
        if not self.can_see(channel, author):
            raise Refused("not a member of this DM")
        if reply_to is not None and not self.one(
                "SELECT 1 FROM messages WHERE id=? AND channel_id=?", reply_to, channel["id"]):
            raise Invalid("reply_to must be a message in the same channel")
        with self.lock:
            mid = self.x("INSERT INTO messages(channel_id, author_id, text, reply_to, created_at) VALUES (?,?,?,?,?)",
                         channel["id"], author["id"], text, reply_to, time.time())
            self.mark_read(channel, author, mid)
            if channel["archived"]:  # a new message brings an archived DM back
                self.x("UPDATE channels SET archived=0 WHERE id=?", channel["id"])
            return self.message(mid)

    def message(self, mid: int) -> dict | None:
        return self.one(self.MSG_SQL + "WHERE m.id=?", mid)

    def messages(self, channel: dict, before: int | None = None, after: int | None = None,
                 limit: int = 100) -> list[dict]:
        limit = max(1, min(limit, 500))
        if after is not None:
            return self.q(self.MSG_SQL + "WHERE m.channel_id=? AND m.id>? ORDER BY m.id LIMIT ?",
                          channel["id"], after, limit)
        rows = self.q(self.MSG_SQL + "WHERE m.channel_id=? AND m.id<? ORDER BY m.id DESC LIMIT ?",
                      channel["id"], before or 2**62, limit)
        return rows[::-1]

    def mark_read(self, channel: dict, p: dict, message_id: int | None = None):
        if message_id is None:
            last = self.one("SELECT MAX(id) AS id FROM messages WHERE channel_id=?", channel["id"])
            message_id = last["id"] or 0
        self.x("""INSERT INTO read_markers VALUES (?,?,?) ON CONFLICT(participant_id, channel_id)
                  DO UPDATE SET last_read_id=MAX(last_read_id, excluded.last_read_id)""",
               p["id"], channel["id"], message_id)

    def inbox(self, p: dict, mark: bool = True) -> list[dict]:
        """Messages that @mention p, or DM p, since p last checked its inbox."""
        start = self.one("SELECT inbox_read_id FROM participants WHERE id=?", p["id"])["inbox_read_id"]
        rows = self.q(self.MSG_SQL + "WHERE m.id>? AND m.author_id!=? AND c.archived=0 AND ("
                      " (c.kind='dm' AND EXISTS(SELECT 1 FROM members x"
                      "  WHERE x.channel_id=c.id AND x.participant_id=?))"
                      " OR instr(lower(m.text), ?) > 0) ORDER BY m.id",
                      start, p["id"], p["id"], "@" + p["name"].lower())
        pat = re.compile(r"@" + re.escape(p["name"]) + r"(?![A-Za-z0-9_])", re.I)
        rows = [r for r in rows if r["kind"] == "dm" or pat.search(r["text"])]
        if mark and rows:
            self.x("UPDATE participants SET inbox_read_id=? WHERE id=?", rows[-1]["id"], p["id"])
        return rows
