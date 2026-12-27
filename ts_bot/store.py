# ts_bot/store.py
"""Пользователи, приглашения и журнал бота — SQLite в data/ts_bot.sqlite3."""
from __future__ import annotations

import os
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import sections as sec

_lock = threading.Lock()
_ready = False


def db_path() -> Path:
    from django.conf import settings
    p = Path(os.getenv("TS_BOT_DB") or Path(settings.BASE_DIR) / "data" / "ts_bot.sqlite3")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def admins() -> set[int]:
    return {int(x) for x in (os.getenv("TS_BOT_ADMINS") or "").replace(" ", "").split(",") if x.isdigit()}


def is_admin(tg_id: int) -> bool:
    return tg_id in admins()


def _conn():
    global _ready
    c = sqlite3.connect(db_path(), timeout=10)
    c.row_factory = sqlite3.Row
    if not _ready:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS users (tg_id INTEGER PRIMARY KEY, name TEXT, username TEXT, note TEXT,
                active INTEGER DEFAULT 1, sections TEXT, added TEXT, last_seen TEXT);
            CREATE TABLE IF NOT EXISTS invites (code TEXT PRIMARY KEY, note TEXT, sections TEXT, created TEXT,
                expires TEXT, used_by INTEGER, used_at TEXT, by_id INTEGER);
            CREATE TABLE IF NOT EXISTS log (ts TEXT, tg_id INTEGER, action TEXT);
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
        """)
        _ready = True
    return c


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def user(tg_id: int) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()
    return dict(r) if r else None


def users() -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM users ORDER BY active DESC, name")]


def sections_of(tg_id: int) -> set[str]:
    if is_admin(tg_id):
        return set(sec.KEYS)
    u = user(tg_id)
    return set(sec.parse(u["sections"])) if u and u["active"] else set()


def allowed(tg_id: int) -> bool:
    if is_admin(tg_id):
        return True
    u = user(tg_id)
    return bool(u and u["active"])


def can(tg_id: int, key: str) -> bool:
    return key in sections_of(tg_id)


def touch(frm: dict) -> None:
    name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or str(frm["id"])
    with _lock, _conn() as c:
        if is_admin(frm["id"]) and not c.execute("SELECT 1 FROM users WHERE tg_id=?", (frm["id"],)).fetchone():
            c.execute("INSERT INTO users (tg_id, name, username, note, active, sections, added, last_seen) "
                      "VALUES (?,?,?,?,1,?,?,?)", (frm["id"], name, frm.get("username"), "администратор",
                                                  ",".join(sec.KEYS), now(), now()))
        c.execute("UPDATE users SET last_seen=?, name=COALESCE(name, ?), username=? WHERE tg_id=?",
                  (now(), name, frm.get("username"), frm["id"]))


def log(tg_id: int, action: str) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT INTO log VALUES (?,?,?)", (now(), tg_id, action[:200]))
        c.execute("DELETE FROM log WHERE ts < ?", ((datetime.now() - timedelta(days=180)).strftime("%Y-%m-%d"),))


def activity(limit: int = 40) -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT l.ts, l.tg_id, l.action, u.name FROM log l LEFT JOIN users u ON u.tg_id=l.tg_id "
            "ORDER BY l.ts DESC LIMIT ?", (limit,))]


def create_invite(note: str, keys, by_id: int, hours: int = 24) -> str:
    code = secrets.token_urlsafe(9)
    with _lock, _conn() as c:
        c.execute("INSERT INTO invites (code, note, sections, created, expires, by_id) VALUES (?,?,?,?,?,?)",
                  (code, note, ",".join(k for k in sec.KEYS if k in set(keys)), now(),
                   (datetime.now() + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S"), by_id))
    return code


def pending_invites() -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM invites WHERE used_by IS NULL AND expires > ? ORDER BY created DESC", (now(),))]


def cancel_invite(code: str) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE invites SET expires=? WHERE code=?", (now(), code))


def use_invite(code: str, frm: dict) -> dict | None:
    """Приглашение одноразовое и на сутки. Возвращает приглашение, если подошло."""
    with _lock, _conn() as c:
        inv = c.execute("SELECT * FROM invites WHERE code=? AND used_by IS NULL AND expires > ?",
                        (code, now())).fetchone()
        if not inv:
            return None
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or str(frm["id"])
        c.execute("UPDATE invites SET used_by=?, used_at=? WHERE code=?", (frm["id"], now(), code))
        c.execute("INSERT INTO users (tg_id, name, username, note, active, sections, added, last_seen) "
                  "VALUES (?,?,?,?,1,?,?,?) ON CONFLICT(tg_id) DO UPDATE SET active=1, sections=excluded.sections, "
                  "note=excluded.note", (frm["id"], name, frm.get("username"), inv["note"], inv["sections"],
                                         now(), now()))
        return dict(inv)


def grant(frm: dict, keys, note: str = "") -> None:
    name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or str(frm["id"])
    with _lock, _conn() as c:
        c.execute("INSERT INTO users (tg_id, name, username, note, active, sections, added, last_seen) "
                  "VALUES (?,?,?,?,1,?,?,?) ON CONFLICT(tg_id) DO UPDATE SET active=1, sections=excluded.sections",
                  (frm["id"], name, frm.get("username"), note, ",".join(keys), now(), now()))


def set_sections(tg_id: int, keys) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE users SET sections=? WHERE tg_id=?", (",".join(k for k in sec.KEYS if k in set(keys)), tg_id))


def set_active(tg_id: int, active: bool) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE users SET active=? WHERE tg_id=?", (1 if active else 0, tg_id))


def mail_recipients() -> list[int]:
    out = set()
    for u in users():
        if u["active"] and "mail" in sec.parse(u["sections"]):
            out.add(u["tg_id"])
    return sorted(out | admins())


def kv_get(k: str) -> str | None:
    with _conn() as c:
        r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return r[0] if r else None


def kv_set(k: str, v: str) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT INTO kv VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
