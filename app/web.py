"""The one page (what needs you, unusual logs, what was checked) and the frame around it. Every dynamic string is escaped."""
import html
import time
from datetime import datetime

from flask import Flask, Response, redirect, request

import checks
import config
import db
import logs
from version import VERSION

app = Flask(__name__, static_folder="static", static_url_path="/static")
import auth  # noqa: E402
auth.install(app)


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def page(title, body, active="", js="", refresh=False):
    u = None if config.DISABLE_AUTH else auth.current()
    name = u["username"] if u else "Menu"
    menu = ('<div class="usermenu"><button type="button" class="usermenu-btn" aria-haspopup="true" aria-expanded="false" aria-controls="user-menu"><span class="avatar">'
            + esc(name[:1].upper()) + '</span><span class="uname">' + esc(name) + '</span><span class="caret" aria-hidden="true">▾</span></button><div class="menu" id="user-menu">'
            + '<a href="/settings"' + (' aria-current="page"' if active == "settings" else "") + ">Settings</a>"
            + ('<div class="sep"></div><form method="post" action="/logout"><button type="submit">Log out</button></form>' if u else "")
            + '<div class="sep"></div><div class="ver">Mandos ' + esc(VERSION) + "</div></div></div>")
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">'
            + ('<meta http-equiv="refresh" content="60">' if refresh else "") + "<title>" + esc(title)
            + '</title><link rel="icon" href="/static/favicon-6.png"><link rel="apple-touch-icon" href="/static/apple-touch-icon.png"><link rel="stylesheet" href="/static/style.css?v=' + esc(VERSION) + '"></head><body>'
            '<header class="topbar"><a class="brand" href="/"><img class="mark" src="/static/logo.png?v=4" alt="">Mandos</a><span class="spacer"></span>' + menu + "</header>"
            '<main class="container">' + body + '</main><script src="/static/menu.js"></script>' + ("<script>" + js + "</script>" if js else "") + "</body></html>")


# ================================================================ the page
def since(t, now):
    """'14:05' today, 'Dec 19' before that."""
    a, b = datetime.fromtimestamp(t, config.TZ), datetime.fromtimestamp(now, config.TZ)
    return a.strftime("%H:%M") if a.date() == b.date() else a.strftime("%b ") + str(a.day)


def button(action, key, title, label):
    return ('<form method="post" action="/' + action + '"><input type="hidden" name="key" value="' + esc(key) + '"><input type="hidden" name="title" value="' + esc(title)
            + '"><button class="quiet" type="submit">' + label + "</button></form>")


def dashboard(now=None):
    now = now or time.time()
    st, quiet = checks.state, checks.muted()
    found = db.rows("problems", "opened IS NOT NULL AND cleared IS NULL", order="severity, first_seen")      # critical sorts before warning
    open_ = [p for p in found if p["key"] not in quiet]
    loud = [r for r in db.rows("log_now", order="n DESC") if "log:" + r["source"] not in quiet]

    n = len(open_)
    out = ["<h1>" + ("Nothing needs you" if st["at"] else "Waiting for the first check") + "</h1>" if not n else f"<h1>{n} thing{'s' if n > 1 else ''} need{'' if n > 1 else 's'} you</h1>"]
    if st["at"]:
        ago = checks.span(now - st["at"])
        out.append('<p class="dim">Checked ' + ("just now" if ago.startswith("under") else ago + " ago") + "</p>")
    notes = []
    if st["file_error"]:
        notes.append("checks.yaml has a mistake, so the last good version is in use: " + st["file_error"])
    notes += [f"Couldn't check “{name}”: {err}" for name, err in st["broken"]]
    if st["push_error"]:
        notes.append("Pushover didn't take the last message: " + st["push_error"])
    out += ['<p class="error note">' + esc(x) + "</p>" for x in notes]
    for p in open_:
        crit = p["severity"] == "critical"
        out.append('<div class="card row"><div><span class="badge ' + ("crit" if crit else "warn") + '">' + ("Critical" if crit else "Warning") + "</span> <strong>" + esc(p["title"]) + "</strong>"
                   + '<p class="dim small">' + esc((p["detail"] + ". " if p["detail"] else "") + f"Since {since(p['first_seen'], now)}, {checks.span(now - p['first_seen'])}.") + "</p></div>"
                   + button("mute", p["key"], p["title"], "Mute") + "</div>")

    out.append("<h2>Unusual in the logs</h2>")
    if logs.state["error"]:
        out.append('<p class="error note">' + esc("LogLook: " + logs.state["error"]) + "</p>")
    for r in loud:
        name = r["source"].removeprefix("docker:")
        out.append('<div class="card"><div class="row"><div><strong>' + esc(name) + '</strong> <span class="dim small">' + f"{r['n']:,} errors in the last hour, normally about {r['normal']:,}. Since {since(r['since'], now)}.</span>"
                   + ("<p>" + esc(r["sentence"]) + "</p>" if r["sentence"] else "") + "</div>" + button("mute", "log:" + r["source"], name + " logs", "Mute") + "</div>"
                   + ("<pre>" + esc(r["example"]) + "</pre>" if r["example"] else "")
                   + ('<p class="dim small">Sentence written by the local model from this line.</p>' if r["sentence"] else "") + "</div>")
    if not loud:
        d = logs.learned_days(now)
        out.append('<div class="card dim">' + (f"Learning what normal looks like: day {d + 1} of 7." if d < 7 else "Nothing louder than normal.") + "</div>")

    if st["overview"]:
        out.append('<h2>What was checked</h2><div class="card"><table class="facts">')
        for name, text in st["overview"]:
            mine = [p for p in found if p["grp"] == name]
            live = [p for p in mine if p["key"] not in quiet]
            mark = ('<span class="badge ' + ("crit" if any(p["severity"] == "critical" for p in live) else "warn") + f'">{len(live)} to look at</span>' if live
                    else f'<span class="dim small">{len(mine)} muted</span>' if mine else "")
            out.append("<tr><td>" + esc(name) + " " + mark + "</td><td>" + esc(text) + "</td></tr>")
        out.append("</table></div>")

    mutes = db.rows("mutes", order="at DESC")
    if mutes:
        still = {p["key"]: p for p in found}
        noisy = {"log:" + r["source"] for r in db.rows("log_now", order="source")}
        out.append('<h2>Muted</h2><div class="card"><table class="facts">')
        for m in mutes:
            p = still.get(m["key"])
            text = "since " + since(p["first_seen"], now) if p else "still loud" if m["key"] in noisy else "not happening now"
            out.append("<tr><td>" + esc(m["title"]) + '<p class="dim small">' + esc(text[0].upper() + text[1:]) + "</p></td><td>" + button("unmute", m["key"], m["title"], "Unmute") + "</td></tr>")
        out.append("</table></div>")
    return page(f"({n}) Mandos" if n else "Mandos", "".join(out), refresh=True)


@app.get("/")
def root():
    return dashboard()


@app.post("/mute")
def mute():
    key = request.form.get("key", "")
    if db.rows("problems", "key=?", (key,), order="key") or (key.startswith("log:") and db.rows("log_now", "source=?", (key[4:],), order="source")):
        checks.mute(key, request.form.get("title", key)[:200])
    return redirect("/", 303)


@app.post("/unmute")
def unmute():
    checks.unmute(request.form.get("key", ""))
    return redirect("/", 303)


@app.get("/favicon.ico")
def favicon():
    return app.send_static_file("favicon-6.png")


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return app.send_static_file("apple-touch-icon.png")


@app.get("/healthz")
def healthz():
    return {"ok": True, "version": VERSION}


import api  # noqa: E402
import settings_page  # noqa: E402
api.install(app)
settings_page.install(app)
