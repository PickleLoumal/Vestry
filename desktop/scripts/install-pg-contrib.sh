#!/usr/bin/env bash
# Build PostgreSQL contrib modules against the exact embedded server.
#
# Usage:
#   bash desktop/scripts/install-pg-contrib.sh /path/to/pg_config ext [ext ...]
#
# Supported extensions: pg_trgm, pgcrypto
#
# Optional offline inputs:
#   VESTRY_POSTGRES_SOURCE_ARCHIVE=/path/to/postgresql-X.Y.tar.bz2
#   VESTRY_POSTGRES_SOURCE_SHA256_FILE=/path/to/postgresql-X.Y.tar.bz2.sha256
#   VESTRY_OPENSSL_PREFIX=/path/to/openssl@3   # headers only; dylibs stay bundled

set -euo pipefail

PG_CONFIG="${1:-}"
shift || true
if [ -z "$PG_CONFIG" ] || [ ! -x "$PG_CONFIG" ] || [ "$#" -eq 0 ]; then
  echo "usage: $0 /path/to/pg_config <pg_trgm|pgcrypto> [<pg_trgm|pgcrypto> ...]" >&2
  exit 2
fi
PG_CONFIG="$(cd "$(dirname "$PG_CONFIG")" && pwd -P)/$(basename "$PG_CONFIG")"

ALLOWED_EXTENSIONS=" pg_trgm pgcrypto "
EXTENSIONS=()
for extension in "$@"; do
  case "$ALLOWED_EXTENSIONS" in
    *" $extension "*) EXTENSIONS+=("$extension") ;;
    *)
      echo "unsupported PostgreSQL contrib extension: $extension" >&2
      exit 2
      ;;
  esac
done

POSTGRES_VERSION="$("$PG_CONFIG" --version | awk '{print $2}')"
case "$POSTGRES_VERSION" in
  17.*) ;;
  *)
    echo "contrib build requires the PostgreSQL 17 embedded runtime; found ${POSTGRES_VERSION}" >&2
    exit 1
    ;;
esac

ARCHIVE_NAME="postgresql-${POSTGRES_VERSION}.tar.bz2"
CHECKSUM_NAME="${ARCHIVE_NAME}.sha256"
SOURCE_BASE_URL="https://ftp.postgresql.org/pub/source/v${POSTGRES_VERSION}"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/vestry-pg-contrib.XXXXXX")"
cleanup() {
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT

ARCHIVE="$WORK_DIR/$ARCHIVE_NAME"
CHECKSUM="$WORK_DIR/$CHECKSUM_NAME"
if [ -n "${VESTRY_POSTGRES_SOURCE_ARCHIVE:-}" ]; then
  test -f "$VESTRY_POSTGRES_SOURCE_ARCHIVE" || {
    echo "PostgreSQL source archive not found: $VESTRY_POSTGRES_SOURCE_ARCHIVE" >&2
    exit 1
  }
  test -f "${VESTRY_POSTGRES_SOURCE_SHA256_FILE:-}" || {
    echo "VESTRY_POSTGRES_SOURCE_SHA256_FILE is required with an offline archive" >&2
    exit 1
  }
  cp "$VESTRY_POSTGRES_SOURCE_ARCHIVE" "$ARCHIVE"
  cp "$VESTRY_POSTGRES_SOURCE_SHA256_FILE" "$CHECKSUM"
else
  curl --proto '=https' --tlsv1.2 -fsSL "$SOURCE_BASE_URL/$ARCHIVE_NAME" -o "$ARCHIVE"
  curl --proto '=https' --tlsv1.2 -fsSL "$SOURCE_BASE_URL/$CHECKSUM_NAME" -o "$CHECKSUM"
fi

(
  cd "$WORK_DIR"
  shasum -a 256 --check "$CHECKSUM_NAME"
)
tar -xjf "$ARCHIVE" -C "$WORK_DIR"

# PGXS does not quote paths returned by pg_config. Desktop worktrees commonly
# contain spaces, so expose the embedded tree through a temporary path and
# rewrite pg_config's path output to that stable alias.
PG_BINDIR="$("$PG_CONFIG" --bindir)"
PG_ROOT="$(cd "$PG_BINDIR/.." && pwd -P)"
PG_PACKAGE_ROOT="$(cd "$PG_ROOT/.." && pwd -P)"
PG_DYLIB_ROOT="$PG_PACKAGE_ROOT/.dylibs"
PG_ROOT_ALIAS="$WORK_DIR/pg"
PG_DYLIB_ALIAS="$WORK_DIR/dylibs"
PG_CONFIG_WRAPPER="$WORK_DIR/pg_config"
CONFIGURED_SDK="$("$PG_CONFIG" --cppflags | awk '$1 == "-isysroot" { print $2; exit }')"
ACTIVE_SDK="$(xcrun --show-sdk-path)"
ln -s "$PG_ROOT" "$PG_ROOT_ALIAS"
ln -s "$PG_DYLIB_ROOT" "$PG_DYLIB_ALIAS"
{
  echo "#!/usr/bin/env bash"
  printf 'REAL_PG_CONFIG=%q\n' "$PG_CONFIG"
  printf 'REAL_PG_ROOT=%q\n' "$PG_ROOT"
  printf 'PG_ROOT_ALIAS=%q\n' "$PG_ROOT_ALIAS"
  printf 'CONFIGURED_SDK=%q\n' "$CONFIGURED_SDK"
  printf 'ACTIVE_SDK=%q\n' "$ACTIVE_SDK"
  echo '"$REAL_PG_CONFIG" "$@" | sed -e "s|$REAL_PG_ROOT|$PG_ROOT_ALIAS|g" -e "s|$CONFIGURED_SDK|$ACTIVE_SDK|g"'
} > "$PG_CONFIG_WRAPPER"
chmod +x "$PG_CONFIG_WRAPPER"

resolve_openssl_prefix() {
  if [ -n "${VESTRY_OPENSSL_PREFIX:-}" ]; then
    printf '%s\n' "$VESTRY_OPENSSL_PREFIX"
    return 0
  fi
  local candidate
  for candidate in /opt/homebrew/opt/openssl@3 /usr/local/opt/openssl@3; do
    if [ -f "$candidate/include/openssl/evp.h" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

rewrite_pgcrypto_openssl_loader() {
  local dylib="$1"
  local linked
  linked="$(otool -L "$dylib")"
  python3 - "$dylib" "$linked" <<'PY'
import pathlib
import re
import subprocess
import sys

dylib = pathlib.Path(sys.argv[1])
linked = sys.argv[2]
wanted = {
    "libssl": "@loader_path/../../../.dylibs/libssl.3.dylib",
    "libcrypto": "@loader_path/../../../.dylibs/libcrypto.3.dylib",
}
changed = False
for line in linked.splitlines():
    match = re.search(r"^\s+(\S+/(libssl|libcrypto)[^ ]*)", line)
    if match is None:
        continue
    current, library = match.group(1), match.group(2)
    target = wanted[library]
    if current == target:
        continue
    subprocess.run(
        ["install_name_tool", "-change", current, target, str(dylib)],
        check=True,
    )
    changed = True
if not changed and "@loader_path/../../../.dylibs/libcrypto.3.dylib" not in linked:
    raise SystemExit(
        f"{dylib} did not link OpenSSL; pgcrypto cannot provide public.digest"
    )
PY
  otool -L "$dylib" | grep -q '@loader_path/../../../.dylibs/libcrypto.3.dylib' || {
    echo "pgcrypto OpenSSL loader path was not rewritten to the bundled dylibs" >&2
    exit 1
  }
  if otool -L "$dylib" | grep -E '/opt/homebrew/|/usr/local/opt/' >/dev/null; then
    echo "pgcrypto still links a Homebrew OpenSSL instead of the bundled dylibs" >&2
    exit 1
  fi
}

SHARE_DIR="$("$PG_CONFIG" --sharedir)"
PKGLIB_DIR="$("$PG_CONFIG" --pkglibdir)"

for extension in "${EXTENSIONS[@]}"; do
  SOURCE_DIR="$WORK_DIR/postgresql-${POSTGRES_VERSION}/contrib/${extension}"
  EXTRA_CPPFLAGS="-isysroot $ACTIVE_SDK"
  EXTRA_LDFLAGS="-isysroot $ACTIVE_SDK"
  if [ "$extension" = "pgcrypto" ]; then
    OPENSSL_PREFIX="$(resolve_openssl_prefix)" || {
      echo "pgcrypto build requires OpenSSL 3 headers (set VESTRY_OPENSSL_PREFIX)" >&2
      exit 1
    }
    test -f "$PG_DYLIB_ROOT/libssl.3.dylib" || {
      echo "bundled OpenSSL is missing: $PG_DYLIB_ROOT/libssl.3.dylib" >&2
      exit 1
    }
    test -f "$PG_DYLIB_ROOT/libcrypto.3.dylib" || {
      echo "bundled OpenSSL is missing: $PG_DYLIB_ROOT/libcrypto.3.dylib" >&2
      exit 1
    }
    EXTRA_CPPFLAGS="$EXTRA_CPPFLAGS -I$OPENSSL_PREFIX/include"
    EXTRA_LDFLAGS="$EXTRA_LDFLAGS $PG_DYLIB_ALIAS/libssl.3.dylib $PG_DYLIB_ALIAS/libcrypto.3.dylib"
  fi
  make -C "$SOURCE_DIR" \
    USE_PGXS=1 \
    PG_CONFIG="$PG_CONFIG_WRAPPER" \
    CPPFLAGS="$EXTRA_CPPFLAGS" \
    LDFLAGS="$EXTRA_LDFLAGS"
  make -C "$SOURCE_DIR" \
    USE_PGXS=1 \
    PG_CONFIG="$PG_CONFIG_WRAPPER" \
    CPPFLAGS="$EXTRA_CPPFLAGS" \
    LDFLAGS="$EXTRA_LDFLAGS" \
    install

  test -f "$SHARE_DIR/extension/${extension}.control" || {
    echo "${extension} control file was not installed" >&2
    exit 1
  }
  test -f "$PKGLIB_DIR/${extension}.dylib" || {
    echo "${extension} dynamic library was not installed" >&2
    exit 1
  }
  if [ "$extension" = "pgcrypto" ]; then
    rewrite_pgcrypto_openssl_loader "$PKGLIB_DIR/pgcrypto.dylib"
  fi
  echo "${extension} installed for PostgreSQL ${POSTGRES_VERSION}: $PKGLIB_DIR/${extension}.dylib"
done
