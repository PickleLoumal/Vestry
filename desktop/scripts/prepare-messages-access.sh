#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
ELECTRON_MIN_MACOS="$(plutil -extract LSMinimumSystemVersion raw -o - "$DESKTOP_DIR/node_modules/electron/dist/Electron.app/Contents/Info.plist")"
mkdir -p "$DESKTOP_DIR/resources/native"
xcrun swiftc -O -target "$(uname -m)-apple-macosx${ELECTRON_MIN_MACOS}" \
  "$DESKTOP_DIR/native/messages-access/main.swift" \
  -o "$DESKTOP_DIR/resources/native/vestry-messages-access"

cp "$DESKTOP_DIR/native/messages-access/HintArrow.png" "$DESKTOP_DIR/resources/native/HintArrow.png"
