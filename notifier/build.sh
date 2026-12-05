#!/bin/bash
# Builds prtabs.app (the notifier) into the folder given, default ./build.
# Needs a Swift compiler: the Command Line Tools (xcode-select --install) or Xcode.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:-$here/build}"
app="$out/prtabs.app"

clt=/Library/Developer/CommandLineTools
if [ -x "$clt/usr/bin/swiftc" ] && [ -d "$clt/SDKs/MacOSX.sdk" ]; then
    swiftc="$clt/usr/bin/swiftc"; sdk="$clt/SDKs/MacOSX.sdk"
elif swiftc="$(xcrun --find swiftc 2>/dev/null)" && sdk="$(xcrun --show-sdk-path 2>/dev/null)"; then
    :
else
    echo "no Swift compiler found; run: xcode-select --install" >&2
    exit 1
fi

arch="$(uname -m)"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
"$swiftc" -O -swift-version 5 -target "$arch-apple-macos13.0" -sdk "$sdk" \
    "$here/main.swift" -o "$app/Contents/MacOS/prtabs"
cp "$here/Info.plist" "$app/Contents/Info.plist"
cp "$here/../assets/prtabs.icns" "$app/Contents/Resources/prtabs.icns"
codesign --force --sign - "$app" 2>/dev/null
echo "$app"
