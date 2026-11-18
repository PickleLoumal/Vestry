#!/usr/bin/env bash
set -euo pipefail
DESKTOP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(node -p "require(process.argv[1]).version" "$DESKTOP_DIR/native/sparkle/release.json")"
URL="$(node -p "require(process.argv[1]).url" "$DESKTOP_DIR/native/sparkle/release.json")"
SHA256="$(node -p "require(process.argv[1]).sha256" "$DESKTOP_DIR/native/sparkle/release.json")"
CACHE="$DESKTOP_DIR/cache/sparkle-$VERSION"
ARCHIVE_DIR="${VESTRY_RUNTIME_CACHE_ROOT:-$DESKTOP_DIR/cache}"
ARCHIVE="$ARCHIVE_DIR/sparkle-$VERSION-$SHA256.tar.xz"
mkdir -p "$ARCHIVE_DIR" "$CACHE"

candidate="$ARCHIVE"
if [[ ! -f "$ARCHIVE" ]]; then
  candidate="$ARCHIVE.download"
  for attempt in 1 2 3 4; do
    if curl --proto '=https' --tlsv1.2 -fsSL --connect-timeout 20 \
      --speed-limit 1 --speed-time 45 --max-time 360 --continue-at - \
      -o "$candidate" "$URL"; then
      break
    else
      status=$?
    fi
    case "$status" in
      33) rm -f "$candidate" ;; # The server declined the requested byte range.
      5|6|7|18|22|28|35|52|55|56|92) ;; # Reopen the transfer at the bytes already on disk.
      *) exit "$status" ;;
    esac
    [[ "$attempt" -lt 4 ]] || exit "$status"
    sleep "$attempt"
  done
fi

if ! printf '%s  %s\n' "$SHA256" "$candidate" | shasum -a 256 --check >&2; then
  rm -f "$candidate"
  exit 1
fi
if [[ "$candidate" != "$ARCHIVE" ]]; then
  mv "$candidate" "$ARCHIVE"
fi
tar -xf "$ARCHIVE" -C "$CACHE"
printf '%s\n' "$CACHE"
