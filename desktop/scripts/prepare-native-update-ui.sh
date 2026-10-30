#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DESKTOP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
CONTENTS="$DESKTOP_DIR/resources/native/Vestry Update.app/Contents"
mkdir -p "$CONTENTS/MacOS"
xcrun swiftc -O -target "$(uname -m)-apple-macosx12.0" \
  "$DESKTOP_DIR/native/update-ui/main.swift" \
  -o "$CONTENTS/MacOS/Vestry Update"
cat > "$CONTENTS/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>Vestry Update</string>
  <key>CFBundleIdentifier</key><string>com.vestry.desktop.update-ui</string>
  <key>CFBundleName</key><string>Vestry Update</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
