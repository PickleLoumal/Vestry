#!/usr/bin/env bash
# Copy the production renderer without independent studies or development assets.
set -euo pipefail
test "$#" -eq 2 || { echo "usage: copy-product-frontend.sh source destination" >&2; exit 1; }
test -s "$1/index.html"
mkdir -p "$2"
rsync -a --delete --delete-excluded \
  --exclude '.DS_Store' --exclude '*.map' \
  --exclude '/brand-motion/' --exclude '/dot-ui/' --exclude '/previews/' \
  --exclude '/src/' --exclude '/node_modules/' --exclude '/vite.svg' \
  "$1/" "$2/"
