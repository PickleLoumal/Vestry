#!/usr/bin/env bash
set -euo pipefail

source_root=$1
destination_root=$2
for directory in python pg .dylibs node pdf spreadsheets; do
  source_path="$source_root/$directory"
  destination_path="$destination_root/$directory"
  # macOS can clone on a common APFS volume. Existing trees need mirror semantics.
  if [[ ! -e "$destination_path" ]] && cp -cRp "$source_path" "$destination_path"; then
    continue
  fi
  mkdir -p "$destination_path"
  rsync -a --delete "$source_path/" "$destination_path/"
done
