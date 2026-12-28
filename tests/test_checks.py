import pytest

import checks
import config
import db

T = 1_800_000_000
FILE = """
checks:
  - {id: gone, name: "{app} is gone", query: q, for: 10m, detail: "{value:.0f} x"}
  - {id: ups, name: UPS, query: u, severity: critical}
  - {id: boot, name: "{host} restarted", query: b, say_cleared: false}
"""
A = [({"app": "a", "__name__": "up"}, 1.0)]


@pytest.fixture
def go(prom, sent):
    checks.save(FILE)

    def run(minute, **answers):
        prom.update(answers)
        checks.run(T + minute * 60)
        return [m for m, _ in sent]
    return run


def rounds(go, start, end, **answers):
    for m in range(start, end + 1, 2):
        out = go(m, **answers)
    return out


def test_waits_then_tells_once_then_clears_once(go):
    assert rounds(go, 0, 8, q=A) == []
    assert rounds(go, 10, 40) == ["a is gone: 1 x"]
    assert rounds(go, 42, 60, q=[]) == ["a is gone: 1 x", "Cleared: a is gone"]
    assert db.rows("problems", order="key") == []


def test_a_blip_is_never_told(go):
    rounds(go, 0, 8, q=A)
    assert rounds(go, 10, 40, q=[]) == [] and db.rows("problems", order="key") == []


def test_a_short_gap_does_not_clear(go):
    rounds(go, 0, 10, q=A)
    rounds(go, 12, 14, q=[])
    assert rounds(go, 16, 30, q=A) == ["a is gone: 1 x"]


def test_waiting_starts_again_after_an_unwatched_gap(go):
    go(0, q=A)
    go(60, q=A)
    assert go(62) == [] and rounds(go, 64, 70) == ["a is gone: 1 x"]


def test_a_failing_query_neither_opens_nor_clears(go):
    rounds(go, 0, 10, q=A)
    assert rounds(go, 12, 60, q="HTTP 400") == ["a is gone: 1 x"]
    assert checks.state["broken"] == [("{app} is gone", "HTTP 400")]


def test_prometheus_down_is_told_and_leaves_the_rest(go, prom):
    rounds(go, 0, 10, q=A)
    prom["vector(1)"] = "refused"
    out = rounds(go, 12, 30)
    assert out[1].startswith("Prometheus isn't answering") and len(out) == 2 and len(db.rows("problems", order="key")) == 2
    prom["vector(1)"] = [({}, 1.0)]
    assert rounds(go, 32, 50)[2:] == ["Cleared: Prometheus isn't answering"]


def test_mute(go):
    rounds(go, 0, 2, q=A)
    checks.mute(db.rows("problems", order="key")[0]["key"], "a is gone")
    assert rounds(go, 4, 20) == []
    checks.unmute('gone:{"app": "a"}')
    assert rounds(go, 22, 40) == []                       # it was left out on purpose: no late message
    assert rounds(go, 42, 50, q=[]) == []                 # and no 'Cleared' for something never told


def test_muted_after_it_was_told_clears_silently(go):
    rounds(go, 0, 10, q=A)
    checks.mute('gone:{"app": "a"}', "a")
    assert len(rounds(go, 12, 30, q=[])) == 1 and db.rows("problems", order="key") == []


def test_critical_is_high_priority_and_one_message_holds_all(go, sent):
    rounds(go, 0, 8, q=A)
    go(10, u=[({}, 3.0)])
    assert sent == [("UPS\na is gone: 1 x", 1)]


def test_refused_push_is_tried_again_later(go, sent):
    sent.err = "invalid token"
    rounds(go, 0, 12, q=A)
    assert checks.state["push_error"] == "invalid token"
    sent.err = None
    assert rounds(go, 14, 18) == [] and rounds(go, 20, 22) == ["a is gone: 1 x"] and checks.state["push_error"] is None


def test_restart_has_no_cleared_message(go):
    assert rounds(go, 0, 20, b=[({"host": "g"}, 1.0)]) == ["g restarted"]
    assert rounds(go, 22, 40, b=[]) == ["g restarted"] and db.rows("problems", order="key") == []


def test_alerts_off(go):
    config.ALERTS = "off"
    rounds(go, 0, 12, q=A)
    config.ALERTS = "on"
    assert rounds(go, 14, 40, q=[]) == []


def test_removed_check_drops_its_problems(go):
    rounds(go, 0, 10, q=A)
    checks.save("checks: []")
    assert go(12) == ["a is gone: 1 x"] and db.rows("problems", order="key") == []


def test_broken_file_keeps_the_last_good_one(go):
    rounds(go, 0, 2, q=A)
    with open(config.CHECKS_PATH, "w") as f:
        f.write("checks: [")
    assert rounds(go, 4, 12) == ["a is gone: 1 x"] and "YAML" in checks.state["file_error"]


@pytest.mark.parametrize("text,why", [
    ("checks: [", "YAML"), ("- a", "must start"), ("chekcs: []", "unknown sections"), ("checks: {a: 1}", "must be a list"),
    ("checks: [{query: q}]", "needs a name"), ("checks: [{name: a}]", "needs a query"), ("checks: [{name: a, query: q, fro: 5m}]", "fro"),
    ("checks: [{name: a, query: q, for: soon}]", "soon"), ("checks: [{name: a, query: q, severity: bad}]", "severity"),
    ("checks: [{name: a, query: q}, {name: A, query: q}]", "two checks"), ("overview: [{name: a}]", "needs a query"), ("logs: {skip: x}", "skip")])
def test_mistakes_are_refused_and_change_nothing(text, why):
    checks.save("checks: []")
    with pytest.raises(ValueError, match=why):
        checks.save(text)
    assert checks.read() == "checks: []"


def test_first_start_copies_a_valid_default():
    assert checks.load()["checks"] and checks.state["file_error"] is None


def test_fill():
    f = checks.fill
    assert f("{a} {value:.0f}%", {"a": "x", "value": 91.6}) == "x 92%"
    assert f("{value} {value:time} {no}", {"value": 200000.0}) == "200000 2 days ?"
    assert f("{value:time}", {"value": float("inf")}) == "?" and f("{value:zz}", {"value": 1.0}) == "1.0"


def test_shorten_says_how_many_are_left():
    s = checks.shorten(["x" * 300] * 5)
    assert len(s) <= 1024 and s.endswith("and 2 more")


def test_a_line_without_data_is_a_problem_after_an_hour(go, prom):
    checks.save("overview: [{name: Speed, query: s, text: '{value} Mbps'}]")
    assert rounds(go, 0, 10, s=[({}, 5.0)]) == [] and checks.state["overview"] == [("Speed", "5 Mbps")]
    assert rounds(go, 12, 70, s=[]) == [] and checks.state["overview"] == [("Speed", "no data")]
    assert [m.split(":")[0] for m in rounds(go, 72, 74)] == ["Speed"]
    assert rounds(go, 76, 90, s=[({}, 5.0)])[1:] == ["Cleared: Speed: no data"]
