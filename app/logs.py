"""Log sources (from LogLook) that report far more errors than they normally do. Shown on the page only, never sent.

Each source's errors are counted once per clock hour and kept for a week. A source is unusual when the last hour is above
min_errors and three times its second-loudest hour of that week (the second, so that one bad hour does not hide the next)."""
import re
import statistics
import time

import checks
import config
import db
import llm
import sources

LEARN = 7 * 86400
KEEP = 8 * 86400
FACTOR = 3
# A level, not the word: "failed" or "panic" in a normal line is not an error.
LEVELS = (r"\b(?:ERROR|ERRO|ERR|FATAL|CRITICAL|CRIT|SEVERE|PANIC|WARN|WARNING)\b|\b(?i:level|lvl)=\"?(?i:error|fatal|critical|crit|panic|warn)"
          r"|\"level\":\s*\"?(?i:error|fatal|warn|50|60)|[\[|](?i:error|err|fatal|ftl|critical|warn|wrn|warning)[\]|]|\b[EW]! |^(?i:error|fatal|panic|critical): ")

state = {"at": None, "error": None}


def redact(s):
    s = re.sub(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)(?:(?:bearer|basic)\s+)?[^\s'\",]+", r"\1[hidden]", s)
    s = re.sub(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}", r"\1 [hidden]", s)
    s = re.sub(r"(?i)([\w-]*(?:api[_-]?key|token|passw(?:or)?d|passwd|pwd|secret)['\"]?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s&,;'\"]+)", r"\1[hidden]", s)
    return re.sub(r"(\w+://)[^\s/@]+@", r"\1[hidden]@", s)


def normal(source, now):
    """(median, second-loudest) of the last week's hours, or None while still learning. Flagged hours count only after a day, so a
    problem does not become normal while it is going on."""
    r = db.rows("log_hours", "source=? AND hour>=?", (source, int((now - KEEP) // 3600)), order="hour")
    if not r or now - r[0]["hour"] * 3600 < LEARN:
        return None
    n = [x["n"] for x in r if not x["unusual"] or now - x["hour"] * 3600 > 86400]
    return (round(statistics.median(n)), sorted(n)[-2]) if len(n) > 1 else None


def learned_days(now=None):
    r = db.rows("log_hours", order="hour", limit=1)
    return min(7, int(((now or time.time()) - r[0]["hour"] * 3600) // 86400)) if r else 0


def run(now=None):
    now = now or time.time()
    if not config.LOGLOOK_URL:
        state["error"] = "no LogLook address set"
        return
    opts = checks.load()["logs"]
    src = sources.loglook("sources")
    if src.get("error") or "sources" not in src:
        state["error"] = src.get("error") or "not a LogLook answer"
        return
    names = [c["source"] for c in src.get("containers") or []] + [s["name"] for s in src["sources"] if s.get("name")]
    skip = {s.lower() for s in opts["skip"]}
    names = [n for n in names if n.lower().removeprefix("docker:") not in skip and n.lower() not in skip]
    failed = 0
    for n in names:
        r = sources.loglook("top", {"source": n, "hours": 1, "top": 3, "include": LEVELS})
        if r.get("error") or "matched" not in r:
            failed += 1
            continue
        _one(n, int(r["matched"]), r.get("top") or [], opts["min_errors"], now)
    known = names or [""]
    db.run(f"DELETE FROM log_now WHERE source NOT IN ({','.join('?' * len(known))})", known)
    db.run("DELETE FROM log_hours WHERE hour<?", (int((now - KEEP) // 3600),))
    state["error"] = f"{failed} of {len(names)} log sources could not be read" if failed else None
    state["at"] = now


def _one(source, n, top, least, now):
    base = normal(source, now)
    unusual = bool(base) and n >= least and n > FACTOR * base[1]
    hour = int(now // 3600)
    db.run("INSERT INTO log_hours (source, hour, n, unusual) VALUES (?,?,?,?) ON CONFLICT(source, hour) DO UPDATE SET unusual=max(unusual, excluded.unusual)",
           (source, hour, n, int(unusual)))
    if not unusual:
        db.run("DELETE FROM log_now WHERE source=?", (source,))
        return
    old = db.rows("log_now", "source=?", (source,), order="source")
    lines = [redact(str(t.get("example") or "")).strip()[:400] for t in top]
    example, sentence = (old[0]["example"], old[0]["sentence"]) if old else (lines[0] if lines else "", "")
    if not sentence and "log:" + source not in checks.muted():
        example = lines[0] if lines else ""
        sentence = llm.explain(source.removeprefix("docker:"), lines[:1])      # the shown line only, so the sentence matches it
    db.run("INSERT OR REPLACE INTO log_now (source, n, normal, since, example, sentence) VALUES (?,?,?,?,?,?)",
           (source, n, base[0], old[0]["since"] if old else now, example, sentence))
