"""Renders prtabs rows as one self-contained HTML page (CSS and icon inlined,
no network), styled from assets/report.css."""

import os
from datetime import datetime
from html import escape

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def _asset(name):
    with open(os.path.join(ASSETS, name)) as f:
        return f.read()


def _icon():
    svg = _asset("icon.svg")
    return svg.replace('width="1024" height="1024"', 'aria-hidden="true" focusable="false"', 1)


def _pr_ref(r):
    return f'<span class="mono cool">{escape(r["repo"])}#{r["number"]}</span>'


def _title_link(r):
    return f'<a href="{escape(r["url"])}">{escape(r["title"])}</a>'


def _issue_links(r):
    out = []
    for ref in r["closes"]:
        repo, num = ref.split("#")
        out.append(f'<a class="mono" href="https://github.com/{escape(repo)}/issues/{escape(num)}">{escape(ref)}</a>')
    return " ".join(out) or '<span class="muted">none</span>'


def _review_chip(r):
    label = r["status"].split(", ", 1)[-1] if r["status"].startswith("Open") else r["status"]
    return f'<span class="chip chip--cool">{escape(label[:1].upper() + label[1:])}</span>'


def _next_up(waiting, today):
    """For the calm state: the open PR that has waited longest, from its opened date."""
    dated = [r for r in waiting if r.get("opened")]
    if not dated:
        return ""
    r = min(dated, key=lambda r: r["opened"])
    days = (today - datetime.strptime(r["opened"], "%Y-%m-%d").date()).days
    status = r["status"].split(", ", 1)[-1]
    return (f'<p class="next-up"><span>Waiting longest, {days} days, {escape(status)}</span>'
            f'{_title_link(r)}{_pr_ref(r)}</p>')


def _owed(todo, waiting=(), today=None):
    count = len(todo)
    reading = (f'<div class="reading"><span class="reading-value" data-owed="{str(count > 0).lower()}">{count}</span>'
               f'<span class="reading-label">need{"s" if count == 1 else ""} you</span>'
               f'<span class="reading-note">open pull requests where the next move is yours</span></div>')
    if not todo:
        trail = ('<div class="calm"><p class="empty">Nothing needs you. Every open pull request is with its maintainers.'
                 '<span class="muted">The weekly check will tell you when that changes.</span></p>'
                 f'{_next_up(waiting, today) if today else ""}</div>')
    else:
        items = "".join(
            f'<li><span class="act">{escape(r["next"][:1].upper() + r["next"][1:])}</span>'
            f'<span>{_title_link(r)}</span>'
            f'<span class="meta">{_pr_ref(r)}<span class="mono muted">last activity {escape(r["updated"] or "unknown")}</span></span></li>'
            for r in todo)
        trail = f'<div><ol class="trail">{items}</ol></div>'
    return f'<div class="owed">{reading}{trail}</div>'


def _waiting(rows):
    if not rows:
        return '<p class="empty">No open pull requests. Merged and closed ones are in the record below.</p>'
    body = "".join(
        f'<tr><td class="title" data-label="Pull request">{_title_link(r)}{_pr_ref(r)}</td>'
        f'<td data-label="Review">{_review_chip(r)}</td>'
        f'<td class="num mono" data-label="Size">{escape(r["size"])}</td>'
        f'<td class="num mono" data-label="Opened">{escape(r["opened"])}</td>'
        f'<td class="num mono" data-label="Last activity">{escape(r["updated"] or "")}</td></tr>'
        for r in rows)
    return ('<div class="table-wrap"><table class="stack"><thead><tr><th scope="col">Pull request</th>'
            '<th scope="col">Review</th><th scope="col" class="num">Size</th><th scope="col" class="num">Opened</th>'
            f'<th scope="col" class="num">Last activity</th></tr></thead><tbody>{body}</tbody></table></div>')


def _record(rows):
    if not rows:
        return '<p class="empty">Nothing merged or closed yet.</p>'
    body = "".join(
        f'<tr><td class="title" data-label="Pull request">{_title_link(r)}{_pr_ref(r)}</td>'
        f'<td class="closes" data-label="Closes">{_issue_links(r)}</td>'
        f'<td class="num mono" data-label="Size">{escape(r["size"])}</td>'
        f'<td data-label="Result">'
        + ('<span class="chip chip--ok">Merged</span>' if r["state"] == "merged" else '<span class="chip">Closed</span>')
        + f'</td><td class="num mono" data-label="Date">{escape(r["closed"] or "")}</td></tr>'
        for r in rows)
    return ('<div class="table-wrap"><table class="stack"><thead><tr><th scope="col">Pull request</th>'
            '<th scope="col">Closes</th><th scope="col" class="num">Size</th><th scope="col">Result</th>'
            f'<th scope="col" class="num">Date</th></tr></thead><tbody>{body}</tbody></table></div>')


def render(rows, login, checked_at, excluded=()):
    """rows: prtabs.build_rows output. checked_at: a datetime."""
    todo = [r for r in rows if r["next"]]
    waiting = [r for r in rows if r["state"] == "open" and not r["next"]]
    done = [r for r in rows if r["state"] in ("merged", "closed")]
    n = {s: sum(r["state"] == s for r in rows) for s in ("merged", "open", "closed")}
    stamp = checked_at.strftime("%Y-%m-%d %H:%M")
    left_out = ", ".join(sorted(excluded)) or "nothing"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>prtabs: {len(todo)} need{'s' if len(todo) == 1 else ''} you</title>
<meta name="description" content="Open-source pull requests by @{escape(login)}: what needs a reply or a fix, what is with maintainers, and the record.">
<style>
{_asset("report.css")}
</style>
</head>
<body>
<header class="bar"><div class="container">
  <span class="brand">{_icon()}prtabs</span>
  <p class="checked"><span class="login">@{escape(login)}</span><span>checked <time class="mono cool" datetime="{checked_at.isoformat(timespec='minutes')}">{stamp}</time></span></p>
</div></header>
<main class="container">
  <section aria-labelledby="h-owed">
    <div class="section-head"><h1 id="h-owed">What needs you</h1></div>
    {_owed(todo, waiting, checked_at.date())}
  </section>
  <section aria-labelledby="h-waiting">
    <div class="section-head"><h2 id="h-waiting">With maintainers</h2><p>Open, nothing owed by you</p></div>
    {_waiting(waiting)}
  </section>
  <section aria-labelledby="h-record">
    <div class="section-head"><h2 id="h-record">Record</h2></div>
    <dl class="totals">
      <div><dt>Merged</dt><dd>{n['merged']}</dd></div>
      <div><dt>Open</dt><dd>{n['open']}</dd></div>
      <div><dt>Closed</dt><dd>{n['closed']}</dd></div>
    </dl>
    {_record(done)}
  </section>
</main>
<footer><div class="container">
  <p>Read from GitHub with <span class="mono">gh</span>. Pull requests to your own repositories are left out, and so is: {escape(left_out)}.</p>
  <p>Refresh with <span class="mono">python3 prtabs.py --html report.html</span>.</p>
</div></footer>
</body>
</html>
"""
