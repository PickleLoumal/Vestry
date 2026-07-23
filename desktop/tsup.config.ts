import { defineConfig } from 'tsup'

export default defineConfig({
  entry: [
    'src/main.ts',
    'src/preload.ts',
    'src/csp.ts',
    'src/desktop-preferences.ts',
    'src/navigation.ts',
    'src/security.ts',
    'src/sentry-scrub.ts',
    'src/sidecar.ts',
    'src/update-policy.ts',
    'src/updater.ts',
  ],
  format: ['cjs'],
  target: 'node20',
  external: ['electron'],
  clean: true,
  sourcemap: true,
})
