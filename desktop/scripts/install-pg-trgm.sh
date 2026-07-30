#!/usr/bin/env bash
# Build PostgreSQL's supplied pg_trgm module against the exact embedded server.
#
# Usage:
#   bash desktop/scripts/install-pg-trgm.sh /path/to/pg_config
#
# Optional offline inputs:
#   VESTRY_POSTGRES_SOURCE_ARCHIVE=/path/to/postgresql-X.Y.tar.bz2
#   VESTRY_POSTGRES_SOURCE_SHA256_FILE=/path/to/postgresql-X.Y.tar.bz2.sha256

set -euo pipefail

PG_CONFIG="${1:-}"
if [ -z "$PG_CONFIG" ] || [ ! -x "$PG_CONFIG" ]; then
  echo "usage: $0 /path/to/pg_config" >&2
  exit 2
fi
PG_CONFIG="$(cd "$(dirname "$PG_CONFIG")" && pwd -P)/$(basename "$PG_CONFIG")"

POSTGRES_VERSION="$("$PG_CONFIG" --version | awk '{print $2}')"
case "$POSTGRES_VERSION" in
  17.*) ;;
  *)
    echo "pg_trgm build requires the PostgreSQL 17 embedded runtime; found ${POSTGRES_VERSION}" >&2
    exit 1
    ;;
esac

ARCHIVE_NAME="postgresql-${POSTGRES_VERSION}.tar.bz2"
CHECKSUM_NAME="${ARCHIVE_NAME}.sha256"
SOURCE_BASE_URL="https://ftp.postgresql.org/pub/source/v${POSTGRES_VERSION}"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/vestry-pg-trgm.XXXXXX")"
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
PG_ROOT_ALIAS="$WORK_DIR/pg"
PG_CONFIG_WRAPPER="$WORK_DIR/pg_config"
CONFIGURED_SDK="$("$PG_CONFIG" --cppflags | awk '$1 == "-isysroot" { print $2; exit }')"
ACTIVE_SDK="$(xcrun --show-sdk-path)"
ln -s "$PG_ROOT" "$PG_ROOT_ALIAS"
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

SOURCE_DIR="$WORK_DIR/postgresql-${POSTGRES_VERSION}/contrib/pg_trgm"
make -C "$SOURCE_DIR" \
  USE_PGXS=1 \
  PG_CONFIG="$PG_CONFIG_WRAPPER" \
  CPPFLAGS="-isysroot $ACTIVE_SDK" \
  LDFLAGS="-isysroot $ACTIVE_SDK"
make -C "$SOURCE_DIR" \
  USE_PGXS=1 \
  PG_CONFIG="$PG_CONFIG_WRAPPER" \
  CPPFLAGS="-isysroot $ACTIVE_SDK" \
  LDFLAGS="-isysroot $ACTIVE_SDK" \
  install

SHARE_DIR="$("$PG_CONFIG" --sharedir)"
PKGLIB_DIR="$("$PG_CONFIG" --pkglibdir)"
test -f "$SHARE_DIR/extension/pg_trgm.control" || {
  echo "pg_trgm control file was not installed" >&2
  exit 1
}
test -f "$PKGLIB_DIR/pg_trgm.dylib" || {
  echo "pg_trgm dynamic library was not installed" >&2
  exit 1
}

echo "pg_trgm installed for PostgreSQL ${POSTGRES_VERSION}: $PKGLIB_DIR/pg_trgm.dylib"
