import { defineConfig } from 'tsup'

export default defineConfig({
  entry: {
    main: 'src/main.ts',
    'menu-bar-content': 'src/menu-bar-content.ts',
    preload: 'src/preload.ts',
    csp: 'src/csp.ts',
    'desktop-preferences': 'src/desktop-preferences.ts',
    navigation: 'src/navigation.ts',
    security: 'src/security.ts',
    sentry: '../packages/telemetry/sentry.ts',
    sidecar: 'src/sidecar.ts',
    'update-policy': 'src/update-policy.ts',
    updater: 'src/updater.ts',
  },
  format: ['cjs'],
  target: 'node20',
  external: ['electron'],
  clean: true,
  sourcemap: true,
})
