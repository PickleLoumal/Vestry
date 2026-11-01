#!/usr/bin/env bash
set -euo pipefail
DESKTOP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(node -p "require(process.argv[1]).version" "$DESKTOP_DIR/native/sparkle/release.json")"
URL="$(node -p "require(process.argv[1]).url" "$DESKTOP_DIR/native/sparkle/release.json")"
SHA256="$(node -p "require(process.argv[1]).sha256" "$DESKTOP_DIR/native/sparkle/release.json")"
CACHE="$DESKTOP_DIR/cache/sparkle-$VERSION"
ARCHIVE="$CACHE.tar.xz"
mkdir -p "$DESKTOP_DIR/cache"
if [[ ! -f "$ARCHIVE" ]]; then
  curl --proto '=https' --tlsv1.2 -fL "$URL" -o "$ARCHIVE.download"
  mv "$ARCHIVE.download" "$ARCHIVE"
fi
printf '%s  %s\n' "$SHA256" "$ARCHIVE" | shasum -a 256 --check >&2
mkdir -p "$CACHE"
tar -xf "$ARCHIVE" -C "$CACHE"
printf '%s\n' "$CACHE"
