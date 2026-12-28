import time

import pytest

import api
import checks
import config
import db
import logs
import settings
import web

XSS = "<script>x</script>"


@pytest.fixture
def c():
    return web.app.test_client()


@pytest.fixture
def h():
    return {"Authorization": "Bearer " + api.new_token("t")}


def problem(key="k", sev="warning", title="jellyfin is gone", opened=1, grp="Containers"):
    now = time.time()
    db.run("INSERT INTO problems (key, check_id, grp, title, detail, severity, first_seen, last_seen, opened) VALUES (?,?,?,?,?,?,?,?,?)", (key, "c", grp, title, "", sev, now - 7300, now, opened))


def test_page_states(c):
    assert "Waiting for the first check" in c.get("/").text
    checks.state.update(at=time.time(), overview=[("Containers", "32 running")])
    assert "Nothing needs you" in c.get("/").text
    problem()
    problem("p", title="pending", opened=None)
    t = c.get("/").text
    assert "1 thing needs you" in t and "2 hours" in t and "1 to look at" in t and "pending" not in t
    c.post("/mute", data={"key": "k", "title": "jellyfin is gone"})
    t = c.get("/").text
    assert "Nothing needs you" in t and "1 muted" in t and "Unmute" in t
    c.post("/unmute", data={"key": "k"})
    assert "1 thing needs you" in c.get("/").text


def test_mute_only_takes_known_keys(c):
    c.post("/mute", data={"key": "nope", "title": "x"})
    assert db.rows("mutes", order="key") == []


def test_everything_is_escaped(c):
    problem(title=XSS)
    db.run("INSERT INTO log_now VALUES (?,?,?,?,?,?)", (XSS, 99, 1, time.time(), XSS, XSS))
    checks.state.update(broken=[(XSS, XSS)], overview=[(XSS, XSS)], file_error=XSS, push_error=XSS)
    logs.state["error"] = XSS
    checks.mute("m", XSS)
    assert XSS not in c.get("/").text


def test_checks_tab(c):
    assert "stopped reporting" in c.get("/settings/checks").text
    r = c.post("/settings/checks", data={"text": "checks: [</textarea>"})
    assert r.status_code == 400 and "Not saved" in r.text and "[</textarea>" not in r.text and "stopped reporting" in checks.read()
    c.post("/settings/checks", data={"text": "checks: []\r\n"})
    assert checks.read() == "checks: []\n"


def test_settings_keep_secrets(c, monkeypatch):
    c.post("/settings/connections", data={"PROM_URL": "http://p/", "LOGLOOK_TOKEN": "topsecret"})
    assert config.PROM_URL == "http://p" and config.LOGLOOK_TOKEN == "topsecret"
    c.post("/settings/connections", data={"LOGLOOK_TOKEN": ""})
    assert config.LOGLOOK_TOKEN == "topsecret" and "topsecret" not in c.get("/settings/connections").text and "topsecret" not in str(settings.public())
    c.post("/settings/connections", data={"LOGLOOK_TOKEN_clear": "1"})
    assert config.LOGLOOK_TOKEN == ""
    assert c.post("/settings/connections", data={"PROM_URL": "ftp://x"}).status_code == 400 and config.PROM_URL == "http://p"
    monkeypatch.setenv("PROM_URL", "http://env")
    c.post("/settings/connections", data={"PROM_URL": "http://other"})
    assert config.PROM_URL != "http://other" and settings.value("PROM_URL") == ("http://env", "env")


def test_api_needs_a_token(c, h):
    for call in (c.get("/api/v1/status"), c.put("/api/v1/checks", data="x"), c.post("/api/v1/run"), c.patch("/api/v1/settings", json={})):
        assert call.status_code == 401
    assert c.get("/api/v1/status", headers=h).status_code == 200


def test_api(c, h, prom, sent):
    assert "unknown" in c.put("/api/v1/checks", data="x: 1", headers=h).json["error"]
    assert c.put("/api/v1/checks", data="checks: [{name: 'é {a}', query: q}]", headers=h).json == {"ok": True}
    prom["q"] = [({"a": "b"}, 1.0)]
    p = c.post("/api/v1/run", headers=h).json["problems"]
    assert p[0]["title"] == "é b" and p[0]["muted"] is False and sent == [("é b", 0)]
    assert c.patch("/api/v1/settings", json={"NOPE": "1"}, headers=h).status_code == 400
    assert c.patch("/api/v1/settings", json={"MANDOS_ALERTS": "off"}, headers=h).json["MANDOS_ALERTS"]["value"] == "off"


def test_token_is_shown_once_and_can_be_deleted(c):
    t = c.post("/settings/tokens/add", data={"name": "cc"}).text
    assert "mandos_" in t and "mandos_" not in c.get("/settings/account").text
    c.post("/settings/tokens/delete", data={"id": db.rows("api_tokens")[0]["id"]})
    assert db.rows("api_tokens") == []
