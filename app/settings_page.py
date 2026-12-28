"""Settings: connections, checks.yaml, account."""
from flask import Response, jsonify, redirect, request
from werkzeug.security import check_password_hash, generate_password_hash

import api
import auth
import checks
import config
import db
import llm
import notify
import settings
import sources
from web import esc, page

TABS = [("connections", "Connections"), ("checks", "Checks"), ("account", "Account")]
# (heading, test, [(key, label, hint)])
SECTIONS = [
    ("Prometheus", "prom", [("PROM_URL", "Address", "")]),
    ("LogLook", "loglook", [("LOGLOOK_URL", "Address", ""), ("LOGLOOK_TOKEN", "API token", "")]),
    ("Pushover", "pushover", [("PUSHOVER_TOKEN", "App token", ""), ("PUSHOVER_USER", "User key", ""), ("MANDOS_BASE_URL", "This page's address", "The link in each notification"),
                              ("MANDOS_ALERTS", "Notifications", "")]),
    ("Local model", "llm", [("LLM_URL", "Address", "OpenAI-compatible, such as llama-swap or Ollama. Optional"), ("LLM_MODEL", "Model", ""), ("LLM_KEY", "API key", "Only if the server wants one")]),
    ("Uptime Kuma", None, [("KUMA_PUSH_URL", "Push address", "Called after every round, so Kuma can tell you when Mandos stops")]),
]
JS = ("document.addEventListener('click',function(e){var b=e.target.closest('button[data-test]');if(!b)return;var o=b.nextElementSibling;o.textContent='Working…';o.className='dim';b.disabled=true;"
      "fetch('/settings/test/'+b.dataset.test,{method:'POST',body:new FormData(b.closest('form'))}).then(function(r){return r.json()}).then(function(j){o.textContent=j.text;o.className=j.ok?'ok':'error'})"
      ".catch(function(x){o.textContent=String(x);o.className='error'}).finally(function(){b.disabled=false})})")


def field(k, label, hint, saved):
    v, src = settings.value(k, saved)
    locked = src == "env"
    hint = "Set by an environment variable" if locked else hint
    dis = " disabled" if locked else ""
    if k == "MANDOS_ALERTS":
        box = '<select name="' + k + '"' + dis + ">" + "".join(f'<option value="{o}"' + (" selected" if v == o else "") + f">{t}</option>" for o, t in (("on", "On"), ("off", "Off"))) + "</select>"
    elif settings.KNOWN[k][1]:
        box = '<input type="password" name="' + k + '" autocomplete="off" placeholder="' + ("Saved. Type to replace it" if v else "Not set") + '"' + dis + ">"
        if v and not locked:
            box += '<span class="clear"><input type="checkbox" name="' + k + '_clear" value="1"> Remove</span>'
    else:
        box = '<input name="' + k + '" value="' + esc(v) + '" autocomplete="off"' + dis + ">"
    return "<label>" + label + box + ('<span class="dim small">' + hint + "</span>" if hint else "") + "</label>"


def connections():
    saved, out = settings.saved(), '<form class="std" method="post" action="/settings/connections">'
    for title, test, fields in SECTIONS:
        out += '<section class="card"><h2>' + title + "</h2>" + "".join(field(*f, saved) for f in fields)
        out += ('<button type="button" class="quiet" data-test="' + test + '">Test</button> <span class="dim"></span>' if test else "") + "</section>"
    return out + '<button type="submit">Save</button></form>'


def checks_tab(text=None):
    return ('<form class="std" method="post" action="/settings/checks"><p class="dim">Changes count from the next round, within two minutes.</p>'
            '<label>checks.yaml<textarea name="text" rows="28" spellcheck="false">' + esc(checks.read() if text is None else text) + '</textarea></label><button type="submit">Save</button></form>')


def account(token=None):
    u, me = None if config.DISABLE_AUTH else auth.current(), ""
    if u:
        me = ('<section class="card"><h2>Password</h2><form class="std" method="post" action="/settings/password"><label>Current password<input type="password" name="current" autocomplete="current-password" required></label>'
              '<label>New password<input type="password" name="password" autocomplete="new-password" required></label><label>Confirm new password<input type="password" name="password2" autocomplete="new-password" required></label>'
              '<button type="submit">Change password</button></form></section>')
    rows = "".join("<tr><td>" + esc(t["name"]) + '<p class="dim small">' + ("Last used " + esc(t["last_used"][:10]) if t["last_used"] else "Never used") + '</p></td><td><form method="post" action="/settings/tokens/delete"><input type="hidden" name="id" value="'
                   + str(t["id"]) + '"><button class="quiet" type="submit">Delete</button></form></td></tr>' for t in db.rows("api_tokens", order="id"))
    return (me + '<section class="card"><h2>API tokens</h2>' + ("<p>Copy it now, it isn't shown again:</p><pre>" + esc(token) + "</pre>" if token else "") + ('<table class="facts">' + rows + "</table>" if rows else "")
            + '<form class="std" method="post" action="/settings/tokens/add"><label>Name<input name="name" maxlength="60" required></label><button type="submit">Create token</button></form></section>')


def show(tab, flash="", ok=True, body=None, status=200):
    body = body or {"connections": connections, "checks": checks_tab, "account": account}[tab]()
    nav = "".join('<a href="/settings/' + k + '"' + (' class="active" aria-current="page"' if k == tab else "") + ">" + v + "</a>" for k, v in TABS)
    return Response(page("Settings - Mandos", '<h1>Settings</h1><nav class="tabs">' + nav + "</nav>" + ('<p class="' + ("ok" if ok else "error") + ' note">' + esc(flash) + "</p>" if flash else "") + body, "settings", JS),
                    status=status, mimetype="text/html")


def run_test(what, form):
    """(ok, text). Tests what is in the boxes; an empty secret box means the saved one."""
    def v(k):
        typed = (form.get(k) or "").strip()
        return typed if k in form and not settings.from_env(k) and (typed or not settings.KNOWN[k][1]) else settings.value(k)[0]
    if what == "pushover":
        err = notify.push("Mandos test", "Test from the Settings page.", token=v("PUSHOVER_TOKEN"), user=v("PUSHOVER_USER"))
        return not err, err or "Sent"
    if what == "llm":
        m = llm.models(v("LLM_URL"), v("LLM_KEY"))
        return (False, m["error"]) if isinstance(m, dict) else (v("LLM_MODEL") in m, "Models: " + ", ".join(m))
    if what == "prom":
        r = sources.get_json(v("PROM_URL").rstrip("/") + "/api/v1/query", {"query": "up"}, timeout=15)
        return (False, r["error"]) if r.get("error") else (True, f"{len((r.get('data') or {}).get('result') or [])} targets")
    if what == "loglook":
        r = sources.get_json(v("LOGLOOK_URL").rstrip("/") + "/v1/sources", headers={"Authorization": "Bearer " + v("LOGLOOK_TOKEN")}, timeout=15)
        return (False, r["error"]) if r.get("error") else (True, f"{len(r.get('sources') or []) + len(r.get('containers') or [])} log sources")
    return False, "unknown test"


def install(app):
    @app.get("/settings")
    def settings_root():
        return redirect("/settings/connections", 303)

    @app.get("/settings/<tab>")
    def settings_tab(tab):
        return show(tab, "Saved." if request.args.get("saved") else "") if tab in dict(TABS) else redirect("/settings/connections", 303)

    @app.post("/settings/connections")
    def connections_save():
        f = request.form
        errs = settings.save({k: f[k] for k in settings.KNOWN if k in f}, [k for k in settings.KNOWN if f.get(k + "_clear")])
        return show("connections", "Not saved: " + "; ".join(errs), False, status=400) if errs else redirect("/settings/connections?saved=1", 303)

    @app.post("/settings/checks")
    def checks_save():
        text = request.form.get("text", "").replace("\r\n", "\n")
        try:
            checks.save(text)
        except ValueError as e:
            return show("checks", f"Not saved: {e}", False, checks_tab(text), 400)
        return redirect("/settings/checks?saved=1", 303)

    @app.post("/settings/test/<what>")
    def settings_test(what):
        ok, text = run_test(what, request.form)
        return jsonify(ok=ok, text=text)

    @app.post("/settings/password")
    def settings_password():
        u, f = auth.current(), request.form
        if not u:
            return redirect("/settings/account", 303)
        err = (None if check_password_hash(u["pw_hash"], f.get("current", "")) else "The current password is wrong.") or auth.check_password(f.get("password", ""), f.get("password2", ""))
        if err:
            return show("account", err, False, status=400)
        db.update("users", u["id"], {"pw_hash": generate_password_hash(f["password"])})
        auth.login_as(db.get("users", u["id"]))     # this session stays; the user's other sessions are logged out
        return show("account", "Password changed. Other sessions are logged out.")

    @app.post("/settings/tokens/add")
    def tokens_add():
        return show("account", body=account(api.new_token(request.form.get("name", "").strip())))

    @app.post("/settings/tokens/delete")
    def tokens_delete():
        db.run("DELETE FROM api_tokens WHERE id=?", (request.form.get("id", ""),))
        return show("account", "Token deleted.")
