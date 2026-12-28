"""SQLite store."""
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT, set_at TEXT);
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT UNIQUE, pw_hash TEXT, createdAt TEXT);
CREATE TABLE IF NOT EXISTS api_tokens (id INTEGER PRIMARY KEY, name TEXT, token_hash TEXT UNIQUE, last_used TEXT, createdAt TEXT);
-- One row per check result that is true now. opened: when it had lasted long enough to count (NULL: still waiting).
-- told: 0 not sent yet, 1 sent, 2 left out on purpose (muted, or alerts off). cleared: gone, waiting for its 'cleared' message.
CREATE TABLE IF NOT EXISTS problems (key TEXT PRIMARY KEY, check_id TEXT, grp TEXT, title TEXT, detail TEXT, severity TEXT,
  first_seen REAL, last_seen REAL, opened REAL, cleared REAL, told INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS mutes (key TEXT PRIMARY KEY, title TEXT, at REAL);
-- Errors per log source and clock hour: what 'normal' is worked out from. unusual: that hour was flagged.
CREATE TABLE IF NOT EXISTS log_hours (source TEXT, hour INTEGER, n INTEGER, unusual INTEGER DEFAULT 0, PRIMARY KEY (source, hour));
-- Log sources that are louder than normal right now.
CREATE TABLE IF NOT EXISTS log_now (source TEXT PRIMARY KEY, n INTEGER, normal INTEGER, since REAL, example TEXT, sentence TEXT);
"""

_lock = threading.Lock()
_path = None


def init(path=None):
    global _path
    _path = path or config.DB_PATH
    if _path != ":memory:":
        os.makedirs(os.path.dirname(_path) or ".", exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)


_mem = None


def conn():
    global _mem
    if _path == ":memory:":
        if _mem is None:
            _mem = sqlite3.connect(":memory:", check_same_thread=False)
            _mem.row_factory = sqlite3.Row
        return _Shared(_mem)
    c = sqlite3.connect(_path, timeout=30)
    c.row_factory = sqlite3.Row
    return c


class _Shared:
    """Context manager around the single in-memory connection used by tests."""
    def __init__(self, c): self.c = c
    def __enter__(self): return self.c
    def __exit__(self, *a): self.c.commit()
    def __getattr__(self, n): return getattr(self.c, n)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def insert(table, row):
    row = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in row.items()}
    row.setdefault("createdAt", now_iso())
    cols = ",".join(row)
    with _lock, conn() as c:
        cur = c.execute(f"INSERT INTO {table} ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        return cur.lastrowid


def update(table, id_, fields):
    if not fields:
        return
    with _lock, conn() as c:
        c.execute(f"UPDATE {table} SET {','.join(k + '=?' for k in fields)} WHERE id=?", [*fields.values(), id_])


def rows(table, where="", args=(), order="id DESC", limit=None):
    """Newest first by default."""
    q = f"SELECT * FROM {table}" + (f" WHERE {where}" if where else "") + f" ORDER BY {order}" + (f" LIMIT {int(limit)}" if limit else "")
    with conn() as c:
        return [dict(r) for r in c.execute(q, args)]


def get(table, id_):
    r = rows(table, "id=?", (id_,), limit=1)
    return r[0] if r else None


def run(sql, args=()):
    with _lock, conn() as c:
        return c.execute(sql, args).rowcount
