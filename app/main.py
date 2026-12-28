"""mandos: runs the checks and the log watcher on a timer and serves the page, the settings and the API."""
import threading
import time
import traceback

import checks
import db
import logs
import settings

EVERY_CHECKS, EVERY_LOGS = 120, 900


def loop(job, every):
    while True:
        try:
            job()
        except Exception:  # noqa: BLE001  one bad round must not end the loop
            traceback.print_exc()
        time.sleep(every)


def main():
    db.init()
    settings.apply()
    for job, every in ((checks.run, EVERY_CHECKS), (logs.run, EVERY_LOGS)):
        threading.Thread(target=loop, args=(job, every), daemon=True).start()
    from waitress import serve

    import web
    print("mandos on :8080", flush=True)
    serve(web.app, host="0.0.0.0", port=8080, threads=6)


if __name__ == "__main__":
    main()
