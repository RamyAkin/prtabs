# Changelog

## 1.0.0 (2026-12-05)

First public release.

- Lists your pull requests to other people's repositories and says which open ones are waiting on you: an unanswered comment, requested changes, merge conflicts, a branch behind base, a draft, or two weeks of silence.
- Terminal summary, a self-contained HTML report, a Markdown table and JSON.
- `--watch` for scheduled runs: rewrites the report each run and notifies only when the list of things that need you changes.
- macOS: `install.sh` schedules a daily check with launchd, and a small notifier app posts banners under the prtabs name and icon. Clicking one opens the report.
- Linux: banners through `notify-send`; schedule with cron.
- `--demo` runs everything on made-up data, without `gh`.
