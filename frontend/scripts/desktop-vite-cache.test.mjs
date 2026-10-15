import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { resolveConfig } from 'vite'

const root = fileURLToPath(new URL('../', import.meta.url))
test('desktop ports own separate persistent caches and enforce React deduplication', async () => {
  const previous = process.env.VITE_VESTRY_RUNTIME_MODE
  process.env.VITE_VESTRY_RUNTIME_MODE = 'local_app'
  try {
    const resolve = port => resolveConfig({ root, configFile: path.join(root, 'vite.config.ts'), server: { port } }, 'serve')
    const first = await resolve(5173)
    const second = await resolve(5176)
    const restarted = await resolve(5176)
    assert.notEqual(first.cacheDir, second.cacheDir)
    assert.equal(second.cacheDir, restarted.cacheDir)
    for (const config of [first, second]) {
      assert.equal(config.server.strictPort, true)
      assert.ok(config.resolve.dedupe.includes('react'))
      assert.ok(config.resolve.dedupe.includes('react-dom'))
    }
  } finally {
    if (previous === undefined) delete process.env.VITE_VESTRY_RUNTIME_MODE
    else process.env.VITE_VESTRY_RUNTIME_MODE = previous
  }
})
