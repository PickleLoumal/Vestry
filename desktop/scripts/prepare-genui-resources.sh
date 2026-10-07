#!/usr/bin/env bash
# Assemble the pinned Node runtime and json-render worker.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(dirname "$DESKTOP_DIR")"
RESOURCES="$DESKTOP_DIR/resources"
UNAME_M="$(uname -m)"

# json-render runs its upstream composer in Node; the Electron runAsNode fuse
# remains disabled. Ship a fixed runtime and a bundle of the pinned npm sources.
echo "==> json-render composer"
NODE_VERSION="22.22.1"
case "$UNAME_M" in
  arm64)
    GENUI_NODE_ARCH="arm64"
    GENUI_NODE_SHA256="679ad4966339e4ef4900f57996714864e4211b898825bb840c3086c419fbcef2"
    ;;
  x86_64)
    GENUI_NODE_ARCH="x64"
    GENUI_NODE_SHA256="07b13722d558790fca20bb1ecf61bde24b7a4863111f7be77fc57251a407359a"
    ;;
esac
GENUI_NODE_ARCHIVE="node-v${NODE_VERSION}-darwin-${GENUI_NODE_ARCH}.tar.gz"
GENUI_NODE_RECEIPT="$RESOURCES/node/runtime-receipt.json"
GENUI_NODE_CACHED=false
if [[ -x "$RESOURCES/node/bin/node" && -f "$GENUI_NODE_RECEIPT" ]]; then
  if node - "$GENUI_NODE_RECEIPT" "$RESOURCES/node/bin/node" "$NODE_VERSION" "$GENUI_NODE_ARCH" "$GENUI_NODE_SHA256" <<'NODE'
const fs = require('node:fs')
const crypto = require('node:crypto')
try {
  const [receipt, binary, version, arch, archiveSha] = process.argv.slice(2)
  const cached = JSON.parse(fs.readFileSync(receipt))
  const binarySha = crypto.createHash('sha256').update(fs.readFileSync(binary)).digest('hex')
  if (cached.version !== version || cached.arch !== arch || cached.archiveSha !== archiveSha || cached.binarySha !== binarySha) process.exit(1)
} catch { process.exit(1) }
NODE
  then GENUI_NODE_CACHED=true; fi
fi
if [[ "$GENUI_NODE_CACHED" != true ]]; then
GENUI_NODE_TEMP="$(mktemp -d)"
trap 'rm -rf "$GENUI_NODE_TEMP"' EXIT
curl --proto '=https' --tlsv1.2 -fL \
  "https://nodejs.org/dist/v${NODE_VERSION}/${GENUI_NODE_ARCHIVE}" \
  -o "$GENUI_NODE_TEMP/node.tar.gz"
printf '%s  %s\n' "$GENUI_NODE_SHA256" "$GENUI_NODE_TEMP/node.tar.gz" | shasum -a 256 --check
tar -xzf "$GENUI_NODE_TEMP/node.tar.gz" -C "$GENUI_NODE_TEMP"
mkdir -p "$RESOURCES/node/bin"
cp "$GENUI_NODE_TEMP/node-v${NODE_VERSION}-darwin-${GENUI_NODE_ARCH}/bin/node" "$RESOURCES/node/bin/node"
cp "$GENUI_NODE_TEMP/node-v${NODE_VERSION}-darwin-${GENUI_NODE_ARCH}/LICENSE" "$RESOURCES/node/LICENSE"
node - "$GENUI_NODE_RECEIPT" "$RESOURCES/node/bin/node" "$NODE_VERSION" "$GENUI_NODE_ARCH" "$GENUI_NODE_SHA256" <<'NODE'
const fs = require('node:fs')
const crypto = require('node:crypto')
const [receipt, binary, version, arch, archiveSha] = process.argv.slice(2)
const binarySha = crypto.createHash('sha256').update(fs.readFileSync(binary)).digest('hex')
fs.writeFileSync(receipt, JSON.stringify({ version, arch, archiveSha, binarySha }))
NODE
rm -rf "$GENUI_NODE_TEMP"
trap - EXIT
else
  echo "==> reusing verified Node runtime ${NODE_VERSION} (${GENUI_NODE_ARCH})"
fi
"$REPO_ROOT/frontend/node_modules/.bin/esbuild" \
  "$REPO_ROOT/frontend/scripts/genui-worker.mjs" --bundle --platform=node --format=cjs \
  --target=node22 --outfile="$RESOURCES/backend/vestry/genui/worker.cjs"
mkdir -p "$RESOURCES/node/licenses"
cp "$REPO_ROOT/frontend/node_modules/@json-render/core/LICENSE" "$RESOURCES/node/licenses/json-render-core.txt"
cp "$REPO_ROOT/frontend/node_modules/@json-render/react/LICENSE" "$RESOURCES/node/licenses/json-render-react.txt"
cp "$REPO_ROOT/frontend/node_modules/zod/LICENSE" "$RESOURCES/node/licenses/zod.txt"
