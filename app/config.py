"""Settings. Most are set on the Settings page or through the API (settings.py writes them onto this module); an environment
variable, when set, wins. Secrets never live in code."""
import os
from zoneinfo import ZoneInfo


def env(name, default=""):
    f = os.environ.get(name + "_FILE")
    if f and os.path.exists(f):
        with open(f) as h:
            return h.read().strip()
    return os.environ.get(name, default)


HERE = os.path.dirname(os.path.abspath(__file__))
TZ = ZoneInfo(env("TZ", "UTC") or "UTC")       # the times shown on the page

# Environment only
DB_PATH = env("MANDOS_DB", os.path.join(os.path.dirname(HERE), "data", "mandos.db"))   # the checkout's data/ when run locally
CHECKS_PATH = env("MANDOS_CHECKS", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "checks.yaml"))
DISABLE_AUTH = env("MANDOS_DISABLE_AUTH", "0") == "1"       # no login screen (then put mandos behind your own gate)

# Filled in by settings.apply()
ALERTS = "on"
BASE_URL = PROM_URL = LOGLOOK_URL = LOGLOOK_TOKEN = ""
PUSHOVER_TOKEN = PUSHOVER_USER = KUMA_PUSH_URL = ""
LLM_URL = LLM_MODEL = LLM_KEY = ""
