#!/bin/bash
# Installs prtabs into ~/.local/share/prtabs and, on macOS, schedules a daily check.
#
#   ./install.sh                 install, check daily at 09:00
#   ./install.sh --at 18:30      install, check daily at 18:30
#   ./install.sh --no-schedule   install without the daily check
#   ./install.sh --uninstall     remove the daily check and the installed files
#
# Safe to re-run: it replaces the installed copy and the schedule, and keeps
# your config and state.
set -euo pipefail

label="io.github.ramyakin.prtabs"
src="$(cd "$(dirname "$0")" && pwd)"
dest="${XDG_DATA_HOME:-$HOME/.local/share}/prtabs"
config="${XDG_CONFIG_HOME:-$HOME/.config}/prtabs/config.json"
plist="$HOME/Library/LaunchAgents/$label.plist"
at="09:00"
schedule=1
uninstall=0

while [ $# -gt 0 ]; do
    case "$1" in
        --at) at="${2:-}"; shift 2 ;;
        --no-schedule) schedule=0; shift ;;
        --uninstall) uninstall=1; shift ;;
        -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
done

is_mac() { [ "$(uname -s)" = "Darwin" ]; }

unschedule() {
    if is_mac && [ -f "$plist" ]; then
        launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
        rm -f "$plist"
    fi
}

if [ "$uninstall" = 1 ]; then
    unschedule
    rm -rf "$dest"
    echo "Removed the daily check and $dest."
    echo "Your config is still at $config; delete it yourself if you want it gone."
    exit 0
fi

if ! [[ "$at" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]]; then
    echo "--at takes a 24-hour time like 09:00 or 18:30, not '$at'" >&2
    exit 2
fi
hour=$((10#${at%:*})); minute=$((10#${at#*:}))

python="$(command -v python3 || true)"
if [ -z "$python" ] || ! "$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "prtabs needs Python 3.9 or newer as python3." >&2
    exit 1
fi
gh="$(command -v gh || true)"
if [ -z "$gh" ]; then
    echo "prtabs needs the GitHub CLI: https://cli.github.com (then run: gh auth login)" >&2
    exit 1
fi
if ! gh auth status >/dev/null 2>&1; then
    echo "Note: gh isn't signed in. Run 'gh auth login' before the first check."
fi

mkdir -p "$dest/assets" "$dest/state"
cp "$src/prtabs.py" "$src/report.py" "$dest/"
cp "$src/assets/report.css" "$src/assets/icon.svg" "$dest/assets/"

if [ ! -f "$config" ]; then
    mkdir -p "$(dirname "$config")"
    printf '{\n  "exclude": []\n}\n' > "$config"
    echo "Created $config (list repos or PR URLs to leave out)."
fi

if ! is_mac; then
    echo "Installed to $dest."
    echo "Daily checks are set up by this script on macOS only. On Linux, add a cron line:"
    echo "  $minute $hour * * * $python $dest/prtabs.py --watch"
    exit 0
fi

if "$src/notifier/build.sh" "$dest" >/dev/null 2>"$dest/build.log"; then
    rm -f "$dest/build.log"
else
    echo "Couldn't build the notifier app (see $dest/build.log); banners will use plain macOS notifications."
fi

# launchd starts jobs with a bare PATH, so record where python3 and gh live.
cat > "$dest/run.sh" <<EOF
#!/bin/bash
export PATH="$(dirname "$gh"):$(dirname "$python"):/usr/bin:/bin"
exec "$python" -I "$dest/prtabs.py" --watch
EOF
chmod +x "$dest/run.sh"

if [ "$schedule" = 0 ]; then
    unschedule
    echo "Installed to $dest, with no daily check. Run $dest/run.sh to check now."
    exit 0
fi

unschedule
mkdir -p "$(dirname "$plist")"
cat > "$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$label</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>$dest/run.sh</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>$hour</integer>
        <key>Minute</key>
        <integer>$minute</integer>
    </dict>
    <key>ProcessType</key>
    <string>Background</string>
    <key>StandardOutPath</key>
    <string>$dest/prtabs.log</string>
    <key>StandardErrorPath</key>
    <string>$dest/prtabs.log</string>
</dict>
</plist>
EOF
launchctl bootstrap "gui/$(id -u)" "$plist"
echo "Installed to $dest. prtabs checks daily at $at (or at the next wake, if the Mac was asleep)."
echo "Check now:  launchctl kickstart gui/\$(id -u)/$label"
echo "The first banner asks for permission to notify; allow it to see them."
