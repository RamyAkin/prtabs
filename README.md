<p align="center"><img src="docs/icon.png" width="96" height="96" alt="prtabs icon: an amber branch flowing into a blue line"></p>

# prtabs

Keep tabs on the pull requests you've opened against other people's projects. Once a day, prtabs checks them on GitHub and tells you which ones are waiting on you.

![gh prtabs --demo in a terminal: three PRs that need you, one with maintainers](docs/demo.gif)

If you contribute to open source, your PRs sit in a dozen repos with a dozen maintainers. A reviewer asks a question on Tuesday, main moves on Thursday and your branch now conflicts, and you find out two weeks later. prtabs reads every PR you've authored and flags the ones where the next move is yours:

1. A person commented or reviewed after your last comment. Bots and approvals are ignored.
2. Changes were requested.
3. The branch has merge conflicts.
4. The branch is behind its base.
5. It's still a draft.
6. Nobody has touched it in 14 days, so it may need a ping.

Everything else shows up as waiting on maintainers. Merged and closed PRs go into a record with their size and linked issue, which is handy for a CV.

prtabs only reads. It never comments, pushes or changes anything on GitHub.

## Requirements

- Python 3.9 or newer. Standard library only, nothing to `pip install`.
- The [GitHub CLI](https://cli.github.com), signed in with `gh auth login`.
- For daily banners: macOS 13 or newer, plus a Swift compiler from the Command Line Tools (`xcode-select --install`). On Linux, cron and `notify-send`.

## Try it

With the GitHub CLI:

```bash
gh extension install RamyAkin/gh-prtabs
```

```bash
gh prtabs --demo
```

`--demo` uses made-up PRs, so you can see the output before signing in to anything. Drop it to see your own, or write the report page:

```bash
gh prtabs
```

```bash
gh prtabs --html report.html && open report.html
```

`gh prtabs install --at 09:00` sets up the daily check described below.

Or from a clone, with `python3 prtabs.py` in place of `gh prtabs`:

```bash
git clone https://github.com/RamyAkin/prtabs.git && cd prtabs && python3 prtabs.py --demo
```

| Command | What you get |
|---|---|
| `gh prtabs` | What needs you and what is waiting, in the terminal |
| `--html FILE` | The report page: one file, no network requests, works on a phone |
| `--table` | Every PR as a Markdown table |
| `--json` | Every PR as JSON |
| `--watch [DIR]` | For scheduled runs: writes the report and notifies only when the list of things that need you changes |
| `--include-own` | Keeps PRs to your own repositories, which are left out by default |
| `--author LOGIN` | Someone else's public PRs, instead of the signed-in account |

## Check daily (macOS)

```bash
./install.sh --at 09:00
```

(Or `gh prtabs install --at 09:00`.)

This copies prtabs to `~/.local/share/prtabs` and schedules a check every day at that time with launchd. If the Mac is asleep then, the check runs when it wakes.

Each run rewrites `~/.local/share/prtabs/state/report.html`. When the list of PRs that need you changes, you get a banner. It comes from a small notifier app, built from source during install, so it shows the prtabs name and icon. Click the banner to open the report:

![The prtabs report: three PRs that need you, one with maintainers, and the record of merged and closed PRs](docs/report.png)

 A new banner replaces the old one, and a quiet day sends none. The first banner asks for permission to notify.

```bash
./install.sh --at 18:30
```

Run it again to change the time or update after a `git pull`. With the extension, `gh prtabs install --at 18:30` does the same. Your config and history are kept. Other options:

- `./install.sh --no-schedule` installs without the daily check.
- `./install.sh --uninstall` removes the check and the installed files, and leaves your config.
- `launchctl kickstart gui/$(id -u)/io.github.ramyakin.prtabs` runs a check now.

Logs go to `~/.local/share/prtabs/prtabs.log`. A failed run, say with no network, leaves the last report in place.

## Check daily (Linux)

```bash
./install.sh
```

This copies the files and prints a cron line for you to add with `crontab -e`. Banners use `notify-send` if it's installed.

## Leaving PRs out

`~/.config/prtabs/config.json` (created by `install.sh`) lists repositories or single PRs to skip:

```json
{
  "exclude": ["some-owner/some-repo", "https://github.com/another-owner/another-repo/pull/12"]
}
```

Set `PRTABS_CONFIG` to use a different file.

## Notes

- A reply inside an inline review thread only counts if GitHub stored it as a review, which it does when you reply from the Files changed tab.
- Merged and closed PRs never change, so their details are cached after the first run. A daily check usually makes one GitHub call per open PR.
- prtabs reads through `gh`, so it can see whatever your `gh` token can see.

## Development

```bash
python3 -m unittest
```

The code is three files: `prtabs.py` (the GitHub reads and the rules), `report.py` (the HTML page) and `notifier/main.swift` (the macOS banner app, built by `notifier/build.sh`). CI runs the tests on macOS and Linux with Python 3.9 and 3.13, and builds the notifier.

## License

MIT
