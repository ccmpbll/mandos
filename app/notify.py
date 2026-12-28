"""Pushover, the only alert channel."""
import config
import sources

API = "https://api.pushover.net/1/messages.json"


def push(title, message, priority=0, url=None, token=None, user=None):
    """None when sent, else why not. token/user: values to try instead of the saved ones (the Test button)."""
    token, user = token or config.PUSHOVER_TOKEN, user or config.PUSHOVER_USER
    if not token or not user:
        return "no Pushover app token or user key"
    data = {"token": token, "user": user, "title": title[:250], "message": message[:1024], "priority": priority}
    if url:
        data.update(url=url, url_title="Open Mandos")
    try:
        r = sources.client().post(API, data=data, timeout=20)
        j = r.json()
        return None if j.get("status") == 1 else ("; ".join(j.get("errors") or []) or f"HTTP {r.status_code}")[:200]
    except Exception as e:  # noqa: BLE001
        return (str(e) or type(e).__name__)[:200]
