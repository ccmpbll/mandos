"""Settings saved from the Settings page or the API. An environment variable (or NAME_FILE), when set, wins over the saved value.
apply() writes the result onto config, so a change counts at once. Secrets are write-only: shown as set or not, never the value."""
import os

import config
import db
import llm

# (config attribute, key / environment variable, secret, default)
FIELDS = [
    ("PROM_URL", "PROM_URL", False, ""), ("LOGLOOK_URL", "LOGLOOK_URL", False, ""), ("LOGLOOK_TOKEN", "LOGLOOK_TOKEN", True, ""),
    ("ALERTS", "MANDOS_ALERTS", False, "on"), ("PUSHOVER_TOKEN", "PUSHOVER_TOKEN", True, ""), ("PUSHOVER_USER", "PUSHOVER_USER", True, ""),
    ("BASE_URL", "MANDOS_BASE_URL", False, ""), ("KUMA_PUSH_URL", "KUMA_PUSH_URL", True, ""),
    ("LLM_URL", "LLM_URL", False, ""), ("LLM_MODEL", "LLM_MODEL", False, ""), ("LLM_KEY", "LLM_KEY", True, ""),
]
on_save = []                 # called after a save; main.py starts a new round with it
KNOWN = {k: (a, secret, default) for a, k, secret, default in FIELDS}


def from_env(k):
    return k in os.environ or os.path.exists(os.environ.get(k + "_FILE") or "")


def saved():
    return {r["key"]: r["value"] for r in db.rows("settings", order="key")}


def value(k, s=None):
    """(value, source) with source 'env', 'saved' or 'default'."""
    s = saved() if s is None else s
    if from_env(k):
        return config.env(k), "env"
    return (s[k], "saved") if k in s else (KNOWN[k][2], "default")


def apply():
    s = saved()
    for k, (attr, _, _) in KNOWN.items():
        v = value(k, s)[0]
        if k.endswith("_URL"):
            v = llm.base_url(v) if k == "LLM_URL" else v.rstrip("/")
        setattr(config, attr, v)


def save(values, clear=()):
    """Unknown keys, keys set by the environment and empty secrets are skipped. Returns errors; with one, nothing is saved."""
    errs, out = [], {}
    clear = [k for k in clear if k in KNOWN and not from_env(k)]
    for k, v in values.items():
        if k not in KNOWN or from_env(k) or k in clear:
            continue
        v = str(v or "").strip()
        if KNOWN[k][1] and not v:
            continue
        if k.endswith("_URL") and v and not v.startswith(("http://", "https://")):
            errs.append(k + ": must start with http:// or https://")
        if k == "MANDOS_ALERTS" and v not in ("on", "off"):
            errs.append(k + ": on or off")
        out[k] = v
    if errs:
        return errs
    for k, v in out.items():
        db.run("INSERT OR REPLACE INTO settings (key, value, set_at) VALUES (?,?,?)", (k, v, db.now_iso()))
    for k in clear:
        db.run("DELETE FROM settings WHERE key=?", (k,))
    apply()
    for f in on_save:
        f()
    return []


def public():
    """For the API: every setting with where it comes from, secrets as set or not set."""
    s, out = saved(), {}
    for k, (_, secret, _) in KNOWN.items():
        v, src = value(k, s)
        out[k] = {"set": bool(v), "source": src} if secret else {"value": v, "source": src}
    return out
