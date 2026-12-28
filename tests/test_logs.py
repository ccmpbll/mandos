import re

import pytest

import checks
import db
import llm
import logs
import sources

T = 1_800_000_000
H = T // 3600


@pytest.fixture
def look(monkeypatch):
    now = {"docker:sonarr": 0}
    seen = []

    def loglook(path, query=None, timeout=60):
        if path == "sources":
            return {"containers": [{"source": s} for s in now if s.startswith("docker:")], "sources": [{"name": "router"}]}
        seen.append(query["source"])
        n = now.get(query["source"], 0)
        return {"error": n} if isinstance(n, str) else {"matched": n, "top": [{"count": n, "example": "boom apikey=abc123 x"}]}
    monkeypatch.setattr(sources, "loglook", loglook)
    monkeypatch.setattr(llm, "explain", lambda s, lines: f"{s} says {lines[0]}")
    now["seen"] = seen
    checks.save("logs: {skip: [Traefik]}")
    return now


def week(source="docker:sonarr", days=8, n=lambda i: 1):
    for i in range(1, days * 24):
        db.run("INSERT INTO log_hours (source, hour, n) VALUES (?,?,?)", (source, H - i, n(i)))


def loud():
    return db.rows("log_now", order="source")


def test_nothing_is_flagged_while_learning(look):
    week(days=6)
    look["docker:sonarr"] = 5000
    logs.run(T)
    assert loud() == [] and logs.learned_days(T) == 5


def test_far_above_normal_is_flagged_redacted_and_goes_away(look):
    week()
    look["docker:sonarr"] = 412
    logs.run(T)
    r = loud()[0]
    assert (r["n"], r["normal"]) == (412, 1) and "abc123" not in str(r) and r["sentence"].startswith("sonarr says boom apikey=[hidden]")
    look["docker:sonarr"] = 2
    logs.run(T + 900)
    assert loud() == []


def test_small_numbers_do_not_count(look):
    week(n=lambda i: 0)
    look["docker:sonarr"] = 19
    logs.run(T)
    assert loud() == []


def test_a_nightly_burst_is_normal_but_one_bad_hour_is_not(look):
    week(n=lambda i: 300 if i % 24 == 0 else 1)
    look["docker:sonarr"] = 310
    logs.run(T)
    assert loud() == []
    db.run("DELETE FROM log_hours")
    week(n=lambda i: 300 if i == 48 else 1)
    logs.run(T)
    assert len(loud()) == 1


def test_an_ongoing_problem_does_not_become_normal(look):
    week()
    look["docker:sonarr"] = 412
    for h in range(12):
        logs.run(T + h * 3600)
    assert len(loud()) == 1 and loud()[0]["since"] == T


def test_unreadable_source_and_skip(look):
    look["docker:traefik"], look["docker:x"] = 5, "HTTP 500"
    logs.run(T)
    assert "docker:traefik" not in look["seen"] and "1 of 3" in logs.state["error"]


@pytest.mark.parametrize("line", ["2026 ERROR (x) no", "[Error] Http: no", "[16:14:04] [ERR] [69] no", "logger=x level=error msg=no", '{"level":"error"}', "2026Z E! [inputs] no",
                                  "[2026/12/27 WARN] no", "panic: runtime error", "|Warn|HttpClient|no", "01 ERR Failed"])
def test_levels_match(line):
    assert re.search(logs.LEVELS, line)


@pytest.mark.parametrize("line", ["started playback of 'ME! (feat. Panic! At The Disco)'", "::INFO::[panic:262] Launching browser", "0 errors, 0 failed", "GET /error 200", "level=info msg=error",
                                  "LogoutAdmin():cred lookup fail", 'error": null}'])
def test_ordinary_lines_do_not(line):
    assert not re.search(logs.LEVELS, line)


@pytest.mark.parametrize("s", ["?apikey=s3cret9&x=1", "Authorization: Bearer s3cret99", "authorization: Basic s3cret99==", '"password": "s3cret9 word"', "X-Api-Key: s3cret9", "https://me:s3cret9@host/", "access_token=s3cret9",
                               "MYSQL_PASSWORD='s3cret9'", "sent Bearer s3cret9999"])
def test_redact(s):
    assert "s3cret" not in logs.redact(s) and "[hidden]" in logs.redact(s)


def test_redact_leaves_the_rest():
    assert logs.redact("GET https://x/api?mode=q&apikey=k&output=json: 502") == "GET https://x/api?mode=q&apikey=[hidden]&output=json: 502"
