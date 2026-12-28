import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["MANDOS_DB"] = ":memory:"
os.environ["MANDOS_CHECKS"] = os.path.join(tempfile.mkdtemp(prefix="mandos-"), "checks.yaml")
sys.path.insert(0, os.path.join(ROOT, "app"))

import pytest  # noqa: E402

import checks  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import logs  # noqa: E402
import notify  # noqa: E402
import settings  # noqa: E402
import sources  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    db._mem = None
    db.init(":memory:")
    for f in (config.CHECKS_PATH, config.CHECKS_PATH + ".bak"):
        if os.path.exists(f):
            os.remove(f)
    checks._good, checks._push_wait = None, 0
    checks.state.update(at=None, broken=[], overview=[], file_error=None, push_error=None)
    logs.state.update(at=None, error=None)
    settings.apply()
    config.PROM_URL, config.LOGLOOK_URL = "http://prom", "http://loglook"
    config.DISABLE_AUTH = True        # test_auth turns the login back on

    def no_network(*a, **k):
        raise AssertionError("a test tried to use the network")
    monkeypatch.setattr(sources, "client", no_network)
    monkeypatch.setattr(sources, "get_json", no_network)


@pytest.fixture
def sent(monkeypatch):
    """What Pushover got: [(message, priority)]. Set sent.err to make it refuse."""
    class Sent(list):
        err = None
    out = Sent()

    def push(title, message, priority=0, url=None, **k):
        if not out.err:
            out.append((message, priority))
        return out.err
    monkeypatch.setattr(notify, "push", push)
    return out


@pytest.fixture
def prom(monkeypatch):
    """Answers by query; anything else is empty. A string is an error."""
    data = {"vector(1)": [({}, 1.0)]}

    def ask(q):
        r = data.get(q, [])
        return {"error": r} if isinstance(r, str) else r
    monkeypatch.setattr(sources, "prom", ask)
    return data
