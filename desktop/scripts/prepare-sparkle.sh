#!/usr/bin/env bash
set -euo pipefail
DESKTOP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SPARKLE="$(bash "$DESKTOP_DIR/scripts/fetch-sparkle.sh")"
HEADERS="$(cd "$DESKTOP_DIR" && node -p "require('node-api-headers').include_dir")"
ELECTRON_MIN_MACOS="$(plutil -extract LSMinimumSystemVersion raw -o - "$DESKTOP_DIR/node_modules/electron/dist/Electron.app/Contents/Info.plist")"
mkdir -p "$DESKTOP_DIR/resources/native" "$DESKTOP_DIR/resources/frameworks"
# Node-API is ABI-stable; this module has no dependency on Electron's V8 ABI.
xcrun clang++ -std=c++17 -fobjc-arc -O2 -bundle -undefined dynamic_lookup \
  -mmacosx-version-min="$ELECTRON_MIN_MACOS" -arch "$(uname -m)" -DNAPI_VERSION=8 \
  -I "$HEADERS" -F "$SPARKLE" -framework AppKit -framework Sparkle \
  -Wl,-rpath,@loader_path/../../Frameworks \
  "$DESKTOP_DIR/native/sparkle/updater.mm" \
  -o "$DESKTOP_DIR/resources/native/vestry-sparkle.node"
rsync -a --delete "$SPARKLE/Sparkle.framework/" "$DESKTOP_DIR/resources/frameworks/Sparkle.framework/"
cp "$SPARKLE/LICENSE" "$DESKTOP_DIR/resources/native/Sparkle-LICENSE"
