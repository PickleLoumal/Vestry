import { defineConfig } from 'tsup'

export default defineConfig({
  entry: ['src/main.ts', 'src/preload.ts', 'src/sentry-scrub.ts'],
  format: ['cjs'],
  target: 'node20',
  external: ['electron'],
  clean: true,
  sourcemap: true,
})
