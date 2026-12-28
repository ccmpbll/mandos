"""mandos: runs the checks and the log watcher on a timer and serves the page, the settings and the API."""
import threading
import traceback

import checks
import db
import logs
import settings

EVERY_CHECKS, EVERY_LOGS = 120, 900


def loop(job, every, wake):
    """Every so many seconds, and at once when wake is set."""
    while True:
        wake.clear()
        try:
            job()
        except Exception:  # noqa: BLE001  one bad round must not end the loop
            traceback.print_exc()
        wake.wait(every)


def main():
    db.init()
    settings.apply()
    for job, every in ((checks.run, EVERY_CHECKS), (logs.run, EVERY_LOGS)):
        wake = threading.Event()
        settings.on_save.append(wake.set)
        threading.Thread(target=loop, args=(job, every, wake), daemon=True).start()
    from waitress import serve

    import web
    print("mandos on :8080", flush=True)
    serve(web.app, host="0.0.0.0", port=8080, threads=6)


if __name__ == "__main__":
    main()
