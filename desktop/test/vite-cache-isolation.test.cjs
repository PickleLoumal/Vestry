const assert = require('node:assert/strict')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const test = require('node:test')

const frontendRoot = path.join(__dirname, '..', '..', 'frontend')

test('desktop renderer resolves an optimizer cache isolated from web tooling', async () => {
  const viteModule = pathToFileURL(
    path.join(frontendRoot, 'node_modules', 'vite', 'dist', 'node', 'index.js')
  ).href
  const { resolveConfig } = await import(viteModule)
  const previousRuntimeMode = process.env.VITE_VESTRY_RUNTIME_MODE
  process.env.VITE_VESTRY_RUNTIME_MODE = 'local_app'

  try {
    const config = await resolveConfig(
      {
        root: frontendRoot,
        configFile: path.join(frontendRoot, 'vite.config.ts'),
      },
      'serve',
      'development'
    )
    assert.equal(config.cacheDir, path.join(frontendRoot, '.cache/node_modules/.vite-desktop-5173'))
    assert.equal(config.server.strictPort, true)
    const otherPort = await resolveConfig(
      { root: frontendRoot, configFile: path.join(frontendRoot, 'vite.config.ts'), server: { port: 5174 } },
      'serve',
      'development'
    )
    assert.equal(otherPort.cacheDir, path.join(frontendRoot, '.cache/node_modules/.vite-desktop-5174'))
    assert.equal(otherPort.server.strictPort, true)
    assert.notEqual(config.cacheDir, otherPort.cacheDir)
    process.env.VITE_VESTRY_RUNTIME_MODE = 'web'
    const web = await resolveConfig(
      { root: frontendRoot, configFile: path.join(frontendRoot, 'vite.config.ts') },
      'serve',
      'development'
    )
    assert.equal(web.cacheDir, path.join(frontendRoot, '.cache/node_modules/.vite'))
    assert.notEqual(config.cacheDir, web.cacheDir)
  } finally {
    if (previousRuntimeMode === undefined) {
      delete process.env.VITE_VESTRY_RUNTIME_MODE
    } else {
      process.env.VITE_VESTRY_RUNTIME_MODE = previousRuntimeMode
    }
  }
})
