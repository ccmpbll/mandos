"""/api/v1, for scripts and Claude Code. Every call needs a bearer token from Settings -> Account, also when the login is off.

  GET   /status     what the page shows
  POST  /run        run the checks now
  GET   /checks     checks.yaml
  PUT   /checks     replace it (body = the text); 400 says what is wrong and changes nothing
  GET   /settings   every setting; secrets only as set or not
  PATCH /settings   {"KEY": "value", "OTHER": null}   null clears one
"""
import hashlib
import secrets

from flask import Response, jsonify, request

import checks
import db
import logs
import settings


def _hash(t):
    return hashlib.sha256(t.encode()).hexdigest()


def new_token(name):
    """The token text; only its hash is kept."""
    t = "mandos_" + secrets.token_urlsafe(32)
    db.insert("api_tokens", {"name": name[:60] or "token", "token_hash": _hash(t)})
    return t


def _authorised():
    h = request.headers.get("Authorization", "")
    r = db.rows("api_tokens", "token_hash=?", (_hash(h[7:].strip()),), limit=1) if h.startswith("Bearer ") else []
    if r:
        db.update("api_tokens", r[0]["id"], {"last_used": db.now_iso()})
    return bool(r)


def status():
    quiet = checks.muted()
    return {"checked_at": checks.state["at"], "file_error": checks.state["file_error"], "push_error": checks.state["push_error"],
            "broken": [{"name": n, "error": e} for n, e in checks.state["broken"]],
            "problems": [{**{k: p[k] for k in ("key", "title", "detail", "severity", "first_seen", "opened")}, "muted": p["key"] in quiet}
                         for p in db.rows("problems", "cleared IS NULL", order="severity, first_seen")],     # opened null: not long enough yet
            "overview": dict(checks.state["overview"]),
            "logs": {"checked_at": logs.state["at"], "error": logs.state["error"], "learned_days": logs.learned_days(),
                     "unusual": [{**r, "muted": "log:" + r["source"] in quiet} for r in db.rows("log_now", order="n DESC")]}}


def install(app):
    @app.before_request
    def api_gate():
        if request.path.startswith("/api/") and not _authorised():
            return jsonify(error="a valid API token is needed (Authorization: Bearer ...)"), 401

    @app.get("/api/v1/status")
    def api_status():
        return jsonify(status())

    @app.post("/api/v1/run")
    def api_run():
        checks.run()
        return jsonify(status())

    @app.get("/api/v1/checks")
    def api_checks():
        return Response(checks.read(), mimetype="text/plain")

    @app.put("/api/v1/checks")
    def api_checks_put():
        try:
            checks.save(request.get_data(as_text=True))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        return jsonify(ok=True)

    @app.get("/api/v1/settings")
    def api_settings():
        return jsonify(settings.public())

    @app.patch("/api/v1/settings")
    def api_settings_patch():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="send a JSON object"), 400
        bad = [k for k in body if k not in settings.KNOWN]
        locked = [k for k in body if settings.from_env(k)]
        errs = (["unknown settings: " + ", ".join(bad)] if bad else ["set by an environment variable: " + ", ".join(locked)] if locked
                else settings.save({k: v for k, v in body.items() if v is not None}, [k for k, v in body.items() if v is None]))
        return (jsonify(error="; ".join(errs)), 400) if errs else jsonify(settings.public())
