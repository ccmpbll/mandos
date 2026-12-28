"""HTTP clients for Prometheus, LogLook and the Uptime Kuma heartbeat. Every call returns data or {'error': ...}; nothing raises."""
import httpx

import config

_client = httpx.Client(follow_redirects=True, headers={"User-Agent": "mandos"})


def client():
    return _client


def get_json(url, params=None, headers=None, timeout=30):
    try:
        r = client().get(url, params=params, headers=headers, timeout=timeout)
        if r.status_code >= 400:
            return {"error": f"HTTP {r.status_code}: {r.text[:200]}"}
        return r.json() if r.content.strip() else {}
    except Exception as e:  # noqa: BLE001
        return {"error": (str(e) or type(e).__name__)[:300]}


def prom(query):
    """[(labels, value)], or {'error': ...}."""
    r = get_json(config.PROM_URL + "/api/v1/query", {"query": query}, timeout=20)
    if r.get("error"):
        return {"error": r["error"]}
    try:
        d = r["data"]
        if d["resultType"] == "scalar":
            return [({}, float(d["result"][1]))]
        return [(x["metric"], float(x["value"][1])) for x in d["result"]]
    except (KeyError, TypeError, ValueError, IndexError):
        return {"error": "not a Prometheus answer"}


def loglook(path, query=None, timeout=60):
    return get_json(config.LOGLOOK_URL + "/v1/" + path, query, {"Authorization": "Bearer " + config.LOGLOOK_TOKEN}, timeout)


def heartbeat():
    if config.KUMA_PUSH_URL:
        get_json(config.KUMA_PUSH_URL, timeout=10)
