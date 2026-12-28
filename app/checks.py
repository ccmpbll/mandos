"""checks.yaml and the problems it finds.

A check is a Prometheus query; every series it returns is a problem once it has lasted `for`. A problem is the check's id plus the
series' labels, so aggregate away labels that change (`max by (host) (...)`). See examples/checks.yaml for the format."""
import json
import math
import os
import re
import shutil
import threading
import time

import yaml

import config
import db
import notify
import sources

CLEAR_AFTER = 300            # seconds a problem must be gone before it counts as cleared
RETRY_PUSH = 600             # after Pushover refused a message
CHECK_KEYS = {"id", "name", "query", "for", "severity", "detail", "group", "say_cleared"}
OVERVIEW_KEYS = {"name", "query", "queries", "text"}
LOG_KEYS = {"skip", "min_errors"}
DEFAULT = os.path.join(os.path.dirname(config.HERE), "examples", "checks.yaml")

state = {"at": None, "broken": [], "overview": [], "file_error": None, "push_error": None}
_good = None                 # the last file that parsed
_push_wait = 0
_lock = threading.Lock()


# ================================================================ the file
def seconds(v):
    m = re.fullmatch(r"(\d+)\s*([smhd]?)", str(v).strip())
    if not m:
        raise ValueError(f"'{v}' is not a time like 5m, 2h or 1d")
    return int(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m[2]]


def _items(doc, section, allowed):
    out = doc.get(section) or []
    if not isinstance(out, list) or not all(isinstance(x, dict) for x in out):
        raise ValueError(f"{section}: must be a list")
    for x in out:
        what = f"{section}: '{x.get('name') or '?'}'"
        if not x.get("name"):
            raise ValueError(f"{section}: every entry needs a name")
        extra = set(x) - allowed
        if extra:
            raise ValueError(f"{what} has unknown fields: " + ", ".join(sorted(map(str, extra))))
    return out


def parse(text):
    """The file as a dict; ValueError says what is wrong with it."""
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValueError("not valid YAML: " + " ".join(str(e).split())[:200]) from None
    if not isinstance(doc, dict):
        raise ValueError("must start with checks:")
    extra = set(doc) - {"checks", "overview", "logs"}
    if extra:
        raise ValueError("unknown sections: " + ", ".join(sorted(map(str, extra))))
    checks, ids = [], set()
    for x in _items(doc, "checks", CHECK_KEYS):
        name = str(x["name"])
        if not isinstance(x.get("query"), str):
            raise ValueError(f"checks: '{name}' needs a query")
        sev = x.get("severity", "warning")
        if sev not in ("warning", "critical"):
            raise ValueError(f"checks: '{name}': severity is warning or critical")
        cid = str(x.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))
        if cid in ids:
            raise ValueError(f"checks: two checks have the id '{cid}'")
        ids.add(cid)
        try:
            wait = seconds(x.get("for", 0))
        except ValueError as e:
            raise ValueError(f"checks: '{name}': {e}") from None
        checks.append({"id": cid, "name": name, "query": x["query"], "for": wait, "severity": sev, "detail": str(x.get("detail") or ""), "group": x.get("group"),
                       "say_cleared": x.get("say_cleared", True) is not False})
    overview = []
    for x in _items(doc, "overview", OVERVIEW_KEYS):
        q = x.get("queries") or ({"value": x["query"]} if x.get("query") else None)
        if not isinstance(q, dict) or not all(isinstance(v, str) for v in q.values()):
            raise ValueError(f"overview: '{x['name']}' needs a query, or queries")
        overview.append({"name": str(x["name"]), "queries": q, "text": str(x.get("text") or "{value}")})
    logs = doc.get("logs") or {}
    if not isinstance(logs, dict) or set(logs) - LOG_KEYS:
        raise ValueError("logs: takes skip and min_errors")
    skip, least = logs.get("skip") or [], logs.get("min_errors", 20)
    if not isinstance(skip, list) or not isinstance(least, int):
        raise ValueError("logs: skip is a list and min_errors a number")
    return {"checks": checks, "overview": overview, "logs": {"skip": [str(s) for s in skip], "min_errors": least}}


def read():
    if not os.path.exists(config.CHECKS_PATH):
        os.makedirs(os.path.dirname(config.CHECKS_PATH) or ".", exist_ok=True)
        shutil.copyfile(DEFAULT, config.CHECKS_PATH)
    with open(config.CHECKS_PATH, encoding="utf-8") as f:
        return f.read()


def load():
    """The current file, or the last good one while it has a mistake in it (state['file_error'] says which)."""
    global _good
    try:
        _good = parse(read())
        state["file_error"] = None
    except (ValueError, OSError) as e:
        state["file_error"] = str(e)
    return _good or parse("")


def save(text):
    """Raises ValueError and changes nothing when the text is wrong. The previous file is kept as checks.yaml.bak."""
    parse(text)
    read()
    tmp = config.CHECKS_PATH + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    shutil.copyfile(config.CHECKS_PATH, config.CHECKS_PATH + ".bak")
    os.replace(tmp, config.CHECKS_PATH)


# ================================================================ words
def span(s):
    """'6 minutes', '2 hours', '3 days'."""
    s = max(0, int(s))
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if s >= size:
            n = s // size
            return f"{n} {unit}" + ("" if n == 1 else "s")
    return "under a minute"


def fill(template, values):
    """{label} and {value}; {value:.0f} formats a number, {value:time} writes seconds as '3 days'."""
    def one(m):
        v = values.get(m[1])
        if v is None:
            return "?"
        try:
            f = float(v)
            if m[2] == "time":
                return span(f) if math.isfinite(f) else "?"
            if m[2]:
                return format(f, m[2])
            return f"{f:g}" if isinstance(v, float) else str(v)
        except (ValueError, OverflowError):
            return str(v)
    return re.sub(r"\{(\w+)(?::([^{}]+))?\}", one, template)


# ================================================================ one round
def muted():
    return {r["key"] for r in db.rows("mutes", order="key")}


def _seen(c, key, labels, value, now):
    vals = {**labels, "value": value}
    title, detail = fill(c["name"], vals), fill(c["detail"], vals)
    old = db.rows("problems", "key=?", (key,), order="key")
    first, opened = now, None
    if old:
        first, opened = old[0]["first_seen"], old[0]["opened"]
        if opened is None and now - old[0]["last_seen"] > CLEAR_AFTER:
            first = now                    # not watched in between (mandos or Prometheus was down): start counting again
    if opened is None and now - first >= c["for"]:
        opened = now
    db.run("INSERT INTO problems (key, check_id, grp, title, detail, severity, first_seen, last_seen, opened) VALUES (?,?,?,?,?,?,?,?,?) "
           "ON CONFLICT(key) DO UPDATE SET grp=excluded.grp, title=excluded.title, detail=excluded.detail, severity=excluded.severity, "
           "first_seen=excluded.first_seen, last_seen=excluded.last_seen, opened=excluded.opened, cleared=NULL",
           (key, c["id"], c["group"], title, detail, c["severity"], first, now, opened))


def _gone(c, seen, now):
    for r in db.rows("problems", "check_id=? AND cleared IS NULL", (c["id"],), order="key"):
        if r["key"] in seen or now - r["last_seen"] < CLEAR_AFTER:
            continue
        if r["told"] == 1 and c["say_cleared"]:
            db.run("UPDATE problems SET cleared=? WHERE key=?", (now, r["key"]))
        else:
            db.run("DELETE FROM problems WHERE key=?", (r["key"],))


PROM_DOWN = {"id": "mandos-prometheus", "name": "Prometheus isn't answering", "for": 600, "severity": "critical",
             "detail": "Nothing else can be checked until it does", "group": None, "say_cleared": True}

# A metric that vanishes makes its check pass, so an overview line without data is a problem too.
NO_DATA = {"id": "mandos-no-data", "name": "{line}: no data", "for": 3600, "severity": "warning",
           "detail": "Prometheus has nothing for it, so it isn't being checked", "say_cleared": True}


def run(now=None):
    """Every check once, then the messages."""
    now = now or time.time()
    with _lock:
        doc = load()
        up = sources.prom("vector(1)") if config.PROM_URL else {"error": "no Prometheus address set"}
        down = isinstance(up, dict)
        if down:
            _seen(PROM_DOWN, PROM_DOWN["id"], {}, 0.0, now)
            state["broken"] = [("Prometheus", up["error"])]
        else:
            _gone(PROM_DOWN, set(), now)
            broken = []
            for c in doc["checks"]:
                r = sources.prom(c["query"])
                if isinstance(r, dict):
                    broken.append((c["name"], r["error"]))      # unknown is not the same as gone: leave its problems alone
                    continue
                seen = set()
                for labels, value in r:
                    labels = {k: v for k, v in labels.items() if k != "__name__"}
                    key = c["id"] + ":" + json.dumps(labels, sort_keys=True)
                    seen.add(key)
                    _seen(c, key, labels, value, now)
                _gone(c, seen, now)
            state["broken"] = broken
            state["overview"] = _overviews(doc["overview"], now)
            state["at"] = now
            ids = [c["id"] for c in doc["checks"]] + [PROM_DOWN["id"], NO_DATA["id"]]
            db.run(f"DELETE FROM problems WHERE check_id NOT IN ({','.join('?' * len(ids))})", ids)
        tell(now)
        if not down:
            sources.heartbeat()


def _overviews(items, now):
    out, empty = [], set()
    for o in items:
        text = _overview(o)
        out.append((o["name"], text or "no data"))
        if text is None:
            key = NO_DATA["id"] + ":" + o["name"]
            empty.add(key)
            _seen({**NO_DATA, "group": o["name"]}, key, {"line": o["name"]}, 0.0, now)
    _gone(NO_DATA, empty, now)
    return out


def _overview(o):
    vals = {}
    for k, q in o["queries"].items():
        r = sources.prom(q)
        if isinstance(r, dict) or not r:
            return None
        vals[k] = r[0][1]
    return fill(o["text"], vals)


def tell(now):
    """One message for everything that started or cleared. A row is marked only after Pushover took the message."""
    global _push_wait
    quiet = muted()
    for r in db.rows("problems", "opened IS NOT NULL AND told=0", order="key"):
        if r["key"] in quiet or config.ALERTS == "off":
            db.run("UPDATE problems SET told=2 WHERE key=?", (r["key"],))
    db.run("DELETE FROM problems WHERE cleared IS NOT NULL AND (? = 'off' OR key IN (SELECT key FROM mutes))", (config.ALERTS,))
    new = db.rows("problems", "opened IS NOT NULL AND told=0 AND cleared IS NULL", order="severity, opened")
    over = db.rows("problems", "cleared IS NOT NULL", order="cleared")
    if not new and not over:
        state["push_error"] = None
        return
    if now < _push_wait:
        return
    lines = [r["title"] + (": " + r["detail"] if r["detail"] else "") for r in new] + ["Cleared: " + r["title"] for r in over]
    err = notify.push("Mandos", shorten(lines), 1 if any(r["severity"] == "critical" for r in new) else 0, config.BASE_URL or None)
    state["push_error"] = err
    if err:
        _push_wait = now + RETRY_PUSH
        return
    _push_wait = 0
    for r in new:
        db.run("UPDATE problems SET told=1 WHERE key=?", (r["key"],))
    for r in over:
        db.run("DELETE FROM problems WHERE key=?", (r["key"],))


def shorten(lines, room=1000):
    out = []
    for i, x in enumerate(lines):
        if sum(len(y) + 1 for y in out) + len(x) > room - 20:
            return "\n".join(out + [f"and {len(lines) - i} more"])
        out.append(x)
    return "\n".join(out)


def mute(key, title):
    db.run("INSERT OR REPLACE INTO mutes (key, title, at) VALUES (?,?,?)", (key, title, time.time()))


def unmute(key):
    db.run("DELETE FROM mutes WHERE key=?", (key,))
