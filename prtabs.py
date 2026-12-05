#!/usr/bin/env python3
"""prtabs: keep tabs on your pull requests to other people's projects.

Read-only. It runs `gh search prs` and `gh pr view` and says which open PRs
are waiting on you. It never comments, pushes or edits anything.

    python3 prtabs.py                   # what needs you, what is waiting
    python3 prtabs.py --html FILE       # the report page
    python3 prtabs.py --table           # every PR, one Markdown table
    python3 prtabs.py --json            # every PR as JSON
    python3 prtabs.py --watch [DIR]     # scheduled use: report, notify on change
    python3 prtabs.py --demo ...        # any of the above on made-up data, no gh
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

__version__ = "1.0.0"

STALE_DAYS = 14
SEARCH_LIMIT = 200
HERE = os.path.dirname(os.path.abspath(__file__))
NOTIFIER = os.path.join(HERE, "prtabs.app")
CONFIG_PATH = os.environ.get("PRTABS_CONFIG") or os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "prtabs", "config.json")
STATE_DIR = os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "prtabs", "state")
BOT_LOGINS = {"gemini-code-assist", "copilot-pull-request-reviewer", "coderabbitai"}
VIEW_FIELDS = ",".join([
    "state", "mergedAt", "reviewDecision", "mergeable", "mergeStateStatus",
    "additions", "deletions", "changedFiles", "isDraft", "updatedAt",
    "closingIssuesReferences", "comments", "reviews",
])


# ---------- gh access (the only part that touches the network) ----------

def gh_json(args, retries=3):
    try:
        out = subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError:
        raise RuntimeError("prtabs needs the GitHub CLI: install it from https://cli.github.com, "
                           "then run `gh auth login`. To try prtabs without it, add --demo.")
    if out.returncode != 0 and retries:
        time.sleep(5)
        return gh_json(args, retries - 1)
    if out.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {out.stderr.strip()}")
    return json.loads(out.stdout)


def fetch(login, open_only=False, cache=None):
    """open_only skips the detail calls for merged/closed PRs (the terminal digest
    doesn't use them). cache, a dict, holds details of merged/closed PRs, which
    never change: entries in it are reused and new ones are added to it."""
    prs = gh_json(["search", "prs", "--author", login, "--limit", str(SEARCH_LIMIT),
                   "--json", "repository,number,title,state,url,createdAt,closedAt"])
    cache = {} if cache is None else cache
    def view(pr):
        return gh_json(["pr", "view", str(pr["number"]), "--repo",
                        pr["repository"]["nameWithOwner"], "--json", VIEW_FIELDS])
    wanted = [pr for pr in prs
              if pr["state"] == "open" or (not open_only and pr["url"] not in cache)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        details = dict(zip((pr["url"] for pr in wanted), pool.map(view, wanted)))
    for pr in prs:
        if pr["state"] != "open":
            if pr["url"] in details:
                cache[pr["url"]] = details[pr["url"]]
            elif pr["url"] in cache:
                details[pr["url"]] = cache[pr["url"]]
    return prs, details


# ---------- pure logic (tested against fixtures) ----------

def parse_time(s):
    if not s or s.startswith("0001-"):
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def is_bot(login):
    return login.endswith("[bot]") or login in BOT_LOGINS


def last_human_activity(detail, me):
    """Return (who, when) of the latest comment/review by a human other than me,
    and when I last spoke. Either may be None."""
    theirs, mine = None, None
    events = [(c["author"]["login"], c.get("createdAt")) for c in detail.get("comments", [])]
    # An approval (or a dismissed review) asks nothing of the author.
    events += [(r["author"]["login"], r.get("submittedAt")) for r in detail.get("reviews", [])
               if r.get("state") not in ("APPROVED", "DISMISSED")]
    for who, when in events:
        t = parse_time(when)
        if t is None:
            continue
        if who == me:
            mine = max(mine, t) if mine else t
        elif not is_bot(who):
            if theirs is None or t > theirs[1]:
                theirs = (who, t)
    return theirs, mine


def next_action(detail, me, now):
    """What the author owes an open PR, most urgent first. None if nothing."""
    theirs, mine = last_human_activity(detail, me)
    if theirs and (mine is None or theirs[1] > mine):
        return f"reply to {theirs[0]}"
    if detail.get("reviewDecision") == "CHANGES_REQUESTED":
        return "address requested changes"
    if detail.get("mergeable") == "CONFLICTING" or detail.get("mergeStateStatus") == "DIRTY":
        return "resolve conflicts"
    if detail.get("mergeStateStatus") == "BEHIND":
        return "update branch"
    if detail.get("isDraft"):
        return "finish draft"
    updated = parse_time(detail.get("updatedAt"))
    if updated and (now - updated).days >= STALE_DAYS:
        return f"quiet {(now - updated).days}d, consider a ping"
    return None


def size(d):
    files = d.get("changedFiles", 0)
    return f"+{d.get('additions', 0)}/-{d.get('deletions', 0)}, {files} file{'' if files == 1 else 's'}"


def status_label(pr, detail):
    state = pr["state"]
    if state == "merged":
        return f"Merged {pr['closedAt'][:10]}"
    if state == "closed":
        return f"Closed {pr['closedAt'][:10]}"
    decision = {"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested",
                "REVIEW_REQUIRED": "awaiting review"}.get(detail.get("reviewDecision"), "open")
    return "Draft" if detail.get("isDraft") else f"Open, {decision}"


def day(s):
    t = parse_time(s)
    return t.strftime("%Y-%m-%d") if t else None


def build_rows(prs, details, me, exclude=(), include_own=False, now=None):
    now = now or datetime.now(timezone.utc)
    rows = []
    for pr in prs:
        repo = pr["repository"]["nameWithOwner"]
        owner = repo.split("/")[0]
        if repo in exclude or pr["url"] in exclude:
            continue
        if owner == me and not include_own:
            continue
        d = details.get(pr["url"], {})
        issues = [f"{i['repository']['owner']['login']}/{i['repository']['name']}#{i['number']}"
                  for i in d.get("closingIssuesReferences", [])]
        rows.append({
            "repo": repo,
            "number": pr["number"],
            "title": pr["title"],
            "url": pr["url"],
            "state": pr["state"],
            "status": status_label(pr, d),
            "size": size(d),
            "closes": issues,
            "next": next_action(d, me, now) if pr["state"] == "open" else None,
            "opened": day(pr.get("createdAt")),
            "updated": day(d.get("updatedAt")),
            "closed": day(pr.get("closedAt")),
        })
    rows.sort(key=sort_key)
    return rows


# Most urgent first: someone waiting on a reply beats a quiet PR.
URGENCY = ["reply to", "address requested", "resolve conflicts", "update branch", "finish draft", "quiet"]


def sort_key(r):
    """Open PRs that need you (by urgency), then open ones that don't, then merged
    and closed PRs, newest first."""
    if r["state"] == "open":
        rank = next((i for i, p in enumerate(URGENCY) if r["next"] and r["next"].startswith(p)), len(URGENCY))
        return (0, rank, r["repo"], -r["number"])
    days = -int((r["closed"] or "0000-00-00").replace("-", ""))
    return (1, days, r["repo"], -r["number"])


def summary(rows):
    n = {s: sum(r["state"] == s for r in rows) for s in ("merged", "open", "closed")}
    todo = sum(r["next"] is not None for r in rows)
    return f"{n['merged']} merged, {n['open']} open, {n['closed']} closed. {todo} need something from you."


def to_markdown(rows):
    esc = lambda s: s.replace("|", "\\|")
    lines = ["| Repo | PR | Title | Size | Closes | Status | Next |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| {} | [#{}]({}) | {} | {} | {} | {} | {} |".format(
            r["repo"], r["number"], r["url"], esc(r["title"]), r["size"],
            ", ".join(r["closes"]) or "", r["status"], r["next"] or ""))
    return "\n".join(lines) + "\n\n" + summary(rows)


def to_digest(rows):
    """Action-first Markdown: what needs you, what is waiting on others, totals."""
    todo = [r for r in rows if r["next"]]
    waiting = [r for r in rows if r["state"] == "open" and not r["next"]]
    out = [f"## Needs you ({len(todo)})"]
    out += [f"- {r['next']}: [{r['repo']}#{r['number']}]({r['url']}) {r['title']}" for r in todo] or ["- nothing"]
    out += ["", f"## Waiting on maintainers ({len(waiting)})"]
    out += [f"- [{r['repo']}#{r['number']}]({r['url']}) {r['status'].lower()}" for r in waiting] or ["- nothing"]
    return "\n".join(out) + "\n\n" + summary(rows)


# The report's two meanings in the terminal: amber is something you must do,
# blue is what GitHub measured.
AMBER, BLUE, DIM, BOLD, RESET = "\033[38;5;214m", "\033[38;5;75m", "\033[2m", "\033[1m", "\033[0m"


def to_terminal(rows):
    """The digest for a person at a terminal: no Markdown syntax, colour-coded."""
    todo = [r for r in rows if r["next"]]
    waiting = [r for r in rows if r["state"] == "open" and not r["next"]]
    ref = lambda r: f"{BLUE}{r['repo']}#{r['number']}{RESET}"
    out = [f"{BOLD}Needs you{RESET}  {AMBER if todo else DIM}{len(todo)}{RESET}"]
    for r in todo:
        out += [f"  {AMBER}{r['next'][:1].upper() + r['next'][1:]}{RESET}  {ref(r)}", f"    {r['title']}", f"    {DIM}{r['url']}{RESET}"]
    if not todo:
        out.append(f"  {DIM}Nothing. Every open pull request is with its maintainers.{RESET}")
    out += ["", f"{BOLD}With maintainers{RESET}  {len(waiting)}"]
    width = max((len(f"{r['repo']}#{r['number']}") for r in waiting), default=0)
    for r in waiting:
        pad = " " * (width - len(f"{r['repo']}#{r['number']}"))
        out.append(f"  {ref(r)}{pad}  {DIM}{r['status'].split(', ', 1)[-1]}{RESET}")
    out += ["", f"{DIM}{summary(rows)}{RESET}"]
    return "\n".join(out)


def use_colour(stream):
    return stream.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


def strip_colour(text):
    for code in (AMBER, BLUE, DIM, BOLD, RESET):
        text = text.replace(code, "")
    return text


def notification_text(rows):
    """(title, subtitle, body) for the banner, or None when nothing needs you."""
    todo = [r for r in rows if r["next"]]
    if not todo:
        return None
    first = todo[0]
    title = f"{len(todo)} pull request{'s need' if len(todo) != 1 else ' needs'} you"
    subtitle = f"{first['next'][:1].upper() + first['next'][1:]}: {first['repo']}#{first['number']}"
    rest = len(todo) - 1
    body = first["title"] if not rest else f"{first['title']}. Plus {rest} more in the report."
    return title, subtitle, body


def action_key(rows):
    """What the watch mode compares between runs: each open PR and its next step."""
    return sorted(f"{r['url']} {r['next']}" for r in rows if r["next"])


def watch(rows, state_dir, notify, report_html=None):
    """Write state_dir/report.html every run (if given), and state_dir/pending-prs.md
    plus a notification only when the action list changed. Returns True if it changed."""
    os.makedirs(state_dir, exist_ok=True)
    state_path = os.path.join(state_dir, "state.json")
    pending_path = os.path.join(state_dir, "pending-prs.md")
    report_path = os.path.join(state_dir, "report.html")
    if report_html is not None:
        with open(report_path, "w") as f:
            f.write(report_html)
    try:
        with open(state_path) as f:
            previous = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        previous = None
    current = action_key(rows)
    if current == previous:
        return False
    stamp = datetime.now().strftime("%Y-%m-%d")
    with open(pending_path, "w") as f:
        f.write(f"# Pull requests, checked {stamp}\n\n" if current else "")
        if current:
            f.write(to_digest(rows) + "\n")
    with open(state_path, "w") as f:
        json.dump(current, f)
    text = notification_text(rows)
    if text:
        notify(*text, open_path=report_path if report_html is not None else pending_path)
    return True


def notify(title, subtitle, body, open_path=None):
    """macOS: post through prtabs.app (own name and icon, a click opens the report),
    else a plain osascript banner. Linux: notify-send if present. Otherwise nothing:
    the report and pending-prs.md are still written."""
    if sys.platform.startswith("linux"):
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "--app-name=prtabs", title, f"{subtitle}\n{body}"],
                           capture_output=True)
        return
    if sys.platform != "darwin":
        return
    if os.path.isdir(NOTIFIER):
        args = ["open", "-n", "-g", "-a", NOTIFIER, "--args",
                "--title", title, "--subtitle", subtitle, "--body", body]
        if open_path:
            args += ["--open", open_path]
        subprocess.run(args, capture_output=True)
        return
    script = (f"display notification {json.dumps(body)} with title {json.dumps(title)} "
              f"subtitle {json.dumps(subtitle)}")
    subprocess.run(["osascript", "-e", script], capture_output=True)


def demo_data(now=None):
    """Made-up PRs covering every state, dated relative to now. Repos are fictional."""
    now = now or datetime.now(timezone.utc)
    ago = lambda days: (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    zero = "0001-01-01T00:00:00Z"
    def pr(repo, n, title, state, opened, closed=zero):
        return {"repository": {"nameWithOwner": repo}, "number": n, "title": title, "state": state,
                "url": f"https://github.com/{repo}/pull/{n}", "createdAt": ago(opened),
                "closedAt": ago(closed) if closed != zero else zero}
    def detail(adds, dels, files, issue=None, updated=1, **kw):
        d = {"additions": adds, "deletions": dels, "changedFiles": files, "updatedAt": ago(updated),
             "comments": [], "reviews": [], "isDraft": False, "mergeable": "MERGEABLE",
             "mergeStateStatus": "BLOCKED", "reviewDecision": "REVIEW_REQUIRED",
             "closingIssuesReferences": [] if issue is None else [
                 {"number": issue[1], "repository": {"name": issue[0].split("/")[1],
                                                     "owner": {"login": issue[0].split("/")[0]}}}]}
        d.update(kw)
        return d
    comment = lambda who, days: {"author": {"login": who}, "createdAt": ago(days)}
    prs = [
        pr("example-org/tidyframe", 812, "Add Series.from_arrow for every backend", "open", 9),
        pr("example-org/lintkit", 3301, "Report re-exported imports once", "open", 20),
        pr("example-org/docsite", 147, "Explain multi-index levels", "open", 30),
        pr("example-org/cli", 95, "Detect a missing C++ runtime in doctor", "open", 40),
        pr("example-org/tidyframe", 790, "Fix time unit handling in the test helper", "merged", 30, 12),
        pr("example-org/parsers", 2210, "Reject misplaced percent signs", "merged", 50, 35),
        pr("example-org/docsite", 131, "Name migration tools for Postgres", "closed", 60, 58),
    ]
    details = {
        prs[0]["url"]: detail(476, 15, 22, ("example-org/tidyframe", 640), updated=2,
                              comments=[comment("you", 5), comment("a-maintainer", 2)]),
        prs[1]["url"]: detail(93, 4, 2, ("example-org/lintkit", 3280), updated=4, mergeable="CONFLICTING"),
        prs[2]["url"]: detail(18, 10, 2, ("example-org/docsite", 99), updated=3, reviewDecision="APPROVED"),
        prs[3]["url"]: detail(97, 0, 3, ("example-org/cli", 51), updated=21),
        prs[4]["url"]: detail(12, 4, 1, ("example-org/tidyframe", 702)),
        prs[5]["url"]: detail(53, 9, 4, ("example-org/parsers", 2101)),
        prs[6]["url"]: detail(12, 0, 1),
    }
    return prs, details


def load_report():
    """report.py from this script's own folder. `python3 -I` (what launchd uses)
    leaves that folder off sys.path, so a plain import would fail there."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("prtabs_report", os.path.join(HERE, "report.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_cache(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(path, cache):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f)
    os.replace(tmp, path)


def load_exclude(path):
    if not path:
        return set()
    with open(path) as f:
        return set(json.load(f).get("exclude", []))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--author", help="GitHub login (default: the account gh is signed in as)")
    p.add_argument("--config", default=CONFIG_PATH if os.path.exists(CONFIG_PATH) else None,
                   help='JSON file: {"exclude": ["owner/repo" or PR URL, ...]} '
                        f"(default: {CONFIG_PATH.replace(os.path.expanduser('~'), '~')}, if it exists)")
    view = p.add_mutually_exclusive_group()
    view.add_argument("--table", action="store_true", help="full table of every PR (CV view)")
    view.add_argument("--json", action="store_true", help="every PR as JSON")
    view.add_argument("--html", metavar="FILE", help="write the styled report page to FILE")
    view.add_argument("--watch", metavar="DIR", nargs="?", const=STATE_DIR,
                      help="write DIR/report.html; notify and write DIR/pending-prs.md when what needs "
                           f"you changed (default DIR: {STATE_DIR.replace(os.path.expanduser('~'), '~')})")
    p.add_argument("--include-own", action="store_true", help="keep PRs to your own repos")
    p.add_argument("--demo", action="store_true", help="use made-up PRs instead of GitHub (no gh needed)")
    p.add_argument("--version", action="version", version=f"prtabs {__version__}")
    a = p.parse_args(argv)
    if a.demo and a.watch:
        p.error("--demo can't be combined with --watch: it would overwrite your real state")

    cache_path = os.path.join(a.watch, "cache.json") if a.watch and not a.demo else None
    cache = load_cache(cache_path) if cache_path else None
    if a.demo:
        me, exclude, (prs, details) = "you", set(), demo_data()
    else:
        me = a.author or gh_json(["api", "user"])["login"]
        exclude = load_exclude(a.config)
        prs, details = fetch(me, open_only=not (a.table or a.json or a.html or a.watch), cache=cache)
    rows = build_rows(prs, details, me, exclude, a.include_own)
    now = datetime.now()
    if a.watch:
        report = load_report()
        changed = watch(rows, a.watch, notify, report.render(rows, me, now, exclude))
        if cache_path:
            save_cache(cache_path, cache)
        print(f"{now:%Y-%m-%d %H:%M} {'changed' if changed else 'no change'}: {summary(rows)}")
    elif a.html:
        report = load_report()
        with open(a.html, "w") as f:
            f.write(report.render(rows, me, now, exclude))
        print(a.html)
    elif a.json:
        print(json.dumps(rows, indent=2))
    elif a.table:
        print(to_markdown(rows))
    else:
        text = to_terminal(rows)
        print(text if use_colour(sys.stdout) else strip_colour(text))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
