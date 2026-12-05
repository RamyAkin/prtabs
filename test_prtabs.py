import os
import tempfile
import unittest
from datetime import datetime, timezone

import prtabs

ME = "me"
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def pr(repo, number, state, closed="0001-01-01T00:00:00Z"):
    return {"repository": {"nameWithOwner": repo}, "number": number, "title": f"t{number}",
            "state": state, "url": f"https://github.com/{repo}/pull/{number}",
            "createdAt": "2026-11-01T00:00:00Z", "closedAt": closed}


def c(who, when):
    return {"author": {"login": who}, "createdAt": when}


def rv(who, when, state="COMMENTED"):
    return {"author": {"login": who}, "submittedAt": when, "state": state}


class NextAction(unittest.TestCase):
    def base(self, **kw):
        d = {"updatedAt": "2026-12-02T00:00:00Z", "comments": [], "reviews": [],
             "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED",
             "reviewDecision": "REVIEW_REQUIRED", "isDraft": False}
        d.update(kw)
        return d

    def test_nothing_owed(self):
        self.assertIsNone(prtabs.next_action(self.base(), ME, NOW))

    def test_unanswered_maintainer_comment(self):
        d = self.base(comments=[c(ME, "2026-11-01T00:00:00Z"), c("maint", "2026-11-02T00:00:00Z")])
        self.assertEqual(prtabs.next_action(d, ME, NOW), "reply to maint")

    def test_answered_comment_is_not_owed(self):
        d = self.base(comments=[c("maint", "2026-11-02T00:00:00Z"), c(ME, "2026-11-03T00:00:00Z")])
        self.assertIsNone(prtabs.next_action(d, ME, NOW))

    def test_review_counts_as_activity(self):
        d = self.base(reviews=[rv("maint", "2026-11-05T00:00:00Z")],
                      comments=[c(ME, "2026-11-04T00:00:00Z")])
        self.assertEqual(prtabs.next_action(d, ME, NOW), "reply to maint")

    def test_approval_needs_no_reply(self):
        d = self.base(comments=[c(ME, "2026-11-04T00:00:00Z")],
                      reviews=[rv("maint", "2026-11-05T00:00:00Z", "APPROVED")])
        self.assertIsNone(prtabs.next_action(d, ME, NOW))

    def test_bots_ignored(self):
        d = self.base(comments=[c("gemini-code-assist", "2026-11-02T00:00:00Z"),
                                c("github-actions[bot]", "2026-11-02T00:00:00Z")])
        self.assertIsNone(prtabs.next_action(d, ME, NOW))

    def test_reply_beats_conflicts(self):
        d = self.base(mergeable="CONFLICTING", comments=[c("maint", "2026-11-02T00:00:00Z")])
        self.assertEqual(prtabs.next_action(d, ME, NOW), "reply to maint")

    def test_conflicts(self):
        self.assertEqual(prtabs.next_action(self.base(mergeable="CONFLICTING"), ME, NOW),
                         "resolve conflicts")

    def test_behind(self):
        self.assertEqual(prtabs.next_action(self.base(mergeStateStatus="BEHIND"), ME, NOW),
                         "update branch")

    def test_changes_requested(self):
        self.assertEqual(prtabs.next_action(self.base(reviewDecision="CHANGES_REQUESTED"), ME, NOW),
                         "address requested changes")

    def test_stale(self):
        d = self.base(updatedAt="2026-11-01T00:00:00Z")
        self.assertEqual(prtabs.next_action(d, ME, NOW), "quiet 32d, consider a ping")

    def test_zero_time_is_none(self):
        self.assertIsNone(prtabs.parse_time("0001-01-01T00:00:00Z"))


class BuildRows(unittest.TestCase):
    def setUp(self):
        self.prs = [
            pr("a/merged", 1, "merged", "2026-11-14T20:14:46Z"),
            pr("b/open", 2, "open"),
            pr("me/own", 3, "merged", "2026-11-16T00:00:00Z"),
            pr("x/awesome", 4, "open"),
            pr("c/closed", 5, "closed", "2026-11-15T12:07:16Z"),
        ]
        self.details = {
            self.prs[0]["url"]: {"additions": 10, "deletions": 2, "changedFiles": 3,
                                 "closingIssuesReferences": [
                                     {"number": 9, "repository": {"name": "merged", "owner": {"login": "a"}}}]},
            self.prs[1]["url"]: {"mergeable": "CONFLICTING", "reviewDecision": "APPROVED",
                                 "updatedAt": "2026-12-01T00:00:00Z", "comments": [], "reviews": []},
        }

    def rows(self, **kw):
        return prtabs.build_rows(self.prs, self.details, ME, exclude={"x/awesome"}, now=NOW, **kw)

    def test_own_and_excluded_dropped(self):
        repos = [r["repo"] for r in self.rows()]
        self.assertNotIn("me/own", repos)
        self.assertNotIn("x/awesome", repos)

    def test_include_own(self):
        self.assertIn("me/own", [r["repo"] for r in self.rows(include_own=True)])

    def test_open_first_then_finished_newest_first(self):
        self.assertEqual([r["state"] for r in self.rows()], ["open", "closed", "merged"])

    def test_fields(self):
        open_row, closed_row, merged_row = self.rows()
        self.assertEqual(open_row["status"], "Open, approved")
        self.assertEqual(open_row["next"], "resolve conflicts")
        self.assertEqual(merged_row["status"], "Merged 2026-11-14")
        self.assertEqual(merged_row["size"], "+10/-2, 3 files")
        self.assertEqual(merged_row["closes"], ["a/merged#9"])
        self.assertIsNone(merged_row["next"])
        self.assertEqual(closed_row["status"], "Closed 2026-11-15")

    def test_markdown_and_summary(self):
        md = prtabs.to_markdown(self.rows())
        self.assertIn("[#2](https://github.com/b/open/pull/2)", md)
        self.assertTrue(md.endswith("1 merged, 1 open, 1 closed. 1 need something from you."))

    def test_size_singular(self):
        self.assertEqual(prtabs.size({"additions": 1, "deletions": 0, "changedFiles": 1}), "+1/-0, 1 file")

    def test_pipe_in_title_escaped(self):
        self.prs[1]["title"] = "a | b"
        self.assertIn("a \\| b", prtabs.to_markdown(self.rows()))


    def test_digest_sections(self):
        d = prtabs.to_digest(self.rows())
        self.assertIn("## Needs you (1)\n- resolve conflicts: [b/open#2]", d)
        self.assertIn("## Waiting on maintainers (0)\n- nothing", d)


class Watch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.sent = []
        self.todo = [{"url": "u1", "next": "resolve conflicts", "state": "open", "repo": "a/b",
                      "number": 1, "title": "t", "status": "Open, open"}]

    def notify(self, title, subtitle, body, open_path=None):
        self.sent.append((title, subtitle, body, open_path))

    def run_watch(self, rows, html=None):
        return prtabs.watch(rows, self.dir, self.notify, html)

    def pending(self):
        with open(os.path.join(self.dir, "pending-prs.md")) as f:
            return f.read()

    def test_first_run_writes_and_notifies(self):
        self.assertTrue(self.run_watch(self.todo))
        self.assertIn("resolve conflicts", self.pending())
        self.assertEqual(self.sent, [("1 pull request needs you", "Resolve conflicts: a/b#1", "t",
                                      os.path.join(self.dir, "pending-prs.md"))])

    def test_unchanged_is_silent(self):
        self.run_watch(self.todo)
        self.assertFalse(self.run_watch(self.todo))
        self.assertEqual(len(self.sent), 1)

    def test_changed_action_notifies_again(self):
        self.run_watch(self.todo)
        self.todo[0]["next"] = "reply to maint"
        self.assertTrue(self.run_watch(self.todo))
        self.assertEqual(len(self.sent), 2)

    def test_cleared_empties_file_without_notifying(self):
        self.run_watch(self.todo)
        self.todo[0]["next"] = None
        self.assertTrue(self.run_watch(self.todo))
        self.assertEqual(self.pending(), "")
        self.assertEqual(len(self.sent), 1)

    def test_report_written_every_run_and_opened_from_banner(self):
        self.run_watch(self.todo, "<html>1</html>")
        self.run_watch(self.todo, "<html>2</html>")
        with open(os.path.join(self.dir, "report.html")) as f:
            self.assertEqual(f.read(), "<html>2</html>")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][3], os.path.join(self.dir, "report.html"))


def row(n, nxt=None, state="open", title="t"):
    return {"repo": "o/r", "number": n, "title": title, "url": f"https://github.com/o/r/pull/{n}",
            "state": state, "status": "Open, approved" if state == "open" else "Merged 2026-11-14",
            "size": "+1/-0, 1 file", "closes": ["o/r#9"], "next": nxt,
            "opened": "2026-11-01", "updated": "2026-12-01", "closed": None if state == "open" else "2026-11-14"}


class NotificationText(unittest.TestCase):
    def test_none_when_clear(self):
        self.assertIsNone(prtabs.notification_text([row(1)]))

    def test_one(self):
        self.assertEqual(prtabs.notification_text([row(1, "reply to maint", title="Fix it")]),
                         ("1 pull request needs you", "Reply to maint: o/r#1", "Fix it"))

    def test_several(self):
        title, _, body = prtabs.notification_text([row(1, "resolve conflicts", title="A"), row(2, "update branch")])
        self.assertEqual(title, "2 pull requests need you")
        self.assertEqual(body, "A. Plus 1 more in the report.")


class Terminal(unittest.TestCase):
    def test_strip_leaves_plain_text(self):
        text = prtabs.strip_colour(prtabs.to_terminal([row(1, "resolve conflicts"), row(2)]))
        self.assertNotIn("\033", text)
        self.assertIn("Needs you  1", text)
        self.assertIn("Resolve conflicts  o/r#1", text)
        self.assertIn("o/r#2  approved", text)

    def test_no_colour_when_piped(self):
        class Pipe:
            def isatty(self):
                return False
        self.assertFalse(prtabs.use_colour(Pipe()))


class Cache(unittest.TestCase):
    def test_merged_details_reused_not_refetched(self):
        calls = []
        prs = [pr("a/b", 1, "merged", "2026-11-14T00:00:00Z"), pr("a/b", 2, "open")]
        def fake(args, retries=3):
            calls.append(args)
            return prs if args[0] == "search" else {"additions": 5}
        real, prtabs.gh_json = prtabs.gh_json, fake
        try:
            cache = {}
            prtabs.fetch("me", cache=cache)
            self.assertIn(prs[0]["url"], cache)
            calls.clear()
            _, details = prtabs.fetch("me", cache=cache)
        finally:
            prtabs.gh_json = real
        viewed = [a[2] for a in calls if a[0] == "pr"]
        self.assertEqual(viewed, ["2"])
        self.assertEqual(details[prs[0]["url"]], {"additions": 5})


class Report(unittest.TestCase):
    def render(self, rows):
        import report
        from datetime import datetime
        return report.render(rows, "me", datetime(2026, 12, 5, 9, 30), {"x/awesome"})

    def test_escapes_and_counts(self):
        html = self.render([row(1, "reply to maint", title="<b>x</b>"), row(2), row(3, state="merged")])
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)
        self.assertNotIn("<b>x</b>", html)
        self.assertIn('data-owed="true">1<', html)
        self.assertIn("<title>prtabs: 1 needs you</title>", html)
        self.assertIn('href="https://github.com/o/r/issues/9"', html)
        self.assertIn("x/awesome", html)

    def test_empty_state(self):
        html = self.render([row(2)])
        self.assertIn("Nothing needs you.", html)
        self.assertIn('data-owed="false">0<', html)

    def test_self_contained(self):
        html = self.render([row(1)])
        self.assertNotIn("<link", html)
        self.assertNotIn("@import", html)
        for fetch in ('src="http', "url(http", "url('http", 'url("http'):
            self.assertNotIn(fetch, html)


class Demo(unittest.TestCase):
    def test_demo_covers_every_state(self):
        prs, details = prtabs.demo_data(NOW)
        rows = prtabs.build_rows(prs, details, "you", now=NOW)
        nexts = {r["next"] for r in rows if r["next"]}
        self.assertIn("reply to a-maintainer", nexts)
        self.assertIn("resolve conflicts", nexts)
        self.assertTrue(any(n.startswith("quiet ") for n in nexts))
        self.assertEqual({r["state"] for r in rows}, {"open", "merged", "closed"})
        self.assertTrue(all(r["repo"].startswith("example-org/") for r in rows))

    def test_order_is_urgency_then_newest(self):
        prs, details = prtabs.demo_data(NOW)
        rows = prtabs.build_rows(prs, details, "you", now=NOW)
        self.assertTrue(rows[0]["next"].startswith("reply to"))
        self.assertEqual(rows[1]["next"], "resolve conflicts")
        self.assertTrue(rows[2]["next"].startswith("quiet"))
        done = [r["closed"] for r in rows if r["state"] != "open"]
        self.assertEqual(done, sorted(done, reverse=True))

    def test_demo_refuses_watch(self):
        with self.assertRaises(SystemExit):
            with open(os.devnull, "w") as devnull:
                import contextlib
                with contextlib.redirect_stderr(devnull):
                    prtabs.main(["--demo", "--watch"])

    def test_missing_gh_message(self):
        real = prtabs.subprocess.run
        def boom(*a, **k):
            raise FileNotFoundError
        prtabs.subprocess.run = boom
        try:
            with self.assertRaises(RuntimeError) as e:
                prtabs.gh_json(["api", "user"])
        finally:
            prtabs.subprocess.run = real
        self.assertIn("cli.github.com", str(e.exception))


if __name__ == "__main__":
    unittest.main()
