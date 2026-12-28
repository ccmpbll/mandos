import threading

import main
import settings


def test_saving_settings_starts_a_round_at_once(monkeypatch):
    monkeypatch.setattr(settings, "on_save", [])
    ran, wake = threading.Semaphore(0), threading.Event()
    settings.on_save.append(wake.set)
    threading.Thread(target=main.loop, args=(ran.release, 3600, wake), daemon=True).start()
    assert ran.acquire(timeout=5)
    assert not ran.acquire(timeout=0.2)              # waiting for its hour
    settings.save({"LOGLOOK_URL": "http://l"})
    assert ran.acquire(timeout=5)
    settings.save({"LOGLOOK_URL": "nonsense"})       # refused: nothing changed
    assert not ran.acquire(timeout=0.2)
