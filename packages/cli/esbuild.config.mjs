import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const packageDirectory = path.dirname(fileURLToPath(import.meta.url))

await build({
  entryPoints: ['src/index.tsx'],
  outfile: 'dist/vestry.js',
  bundle: true,
  packages: 'external',
  alias: {
    '@vestry/runtime-contracts': path.resolve(
      packageDirectory,
      '../runtime-contracts/src/index.ts'
    ),
  },
  platform: 'node',
  target: 'node20',
  format: 'esm',
  sourcemap: true,
  banner: {
    js: '#!/usr/bin/env node',
  },
  external: ['fsevents'],
})
