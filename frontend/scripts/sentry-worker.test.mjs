import assert from 'node:assert/strict'
import { mkdtemp, readFile, readdir, realpath, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build, loadConfigFromFile } from 'vite'

test('the release worker build emits an identifiable chunk with its own hidden map', async (t) => {
  const root = await mkdtemp(join(await realpath(tmpdir()), 'vestry-worker-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  // Select the release config. Only its worker pipeline runs; the upload belongs to the parent.
  process.env.SENTRY_AUTH_TOKEN = 'test'
  process.env.SENTRY_ORG = 'test'
  process.env.SENTRY_RENDERER_PROJECT = 'test'
  const configFile = fileURLToPath(new URL('../vite.config.ts', import.meta.url))
  const { config } = await loadConfigFromFile({ command: 'build', mode: 'production' }, configFile)
  await writeFile(join(root, 'index.html'), '<script type="module" src="/main.js"></script>')
  await writeFile(join(root, 'main.js'), "new Worker(new URL('./worker.js', import.meta.url), {type:'module'}).postMessage(1)")
  await writeFile(join(root, 'worker.js'), 'self.onmessage = event => self.postMessage(event.data)')
  const outDir = join(root, 'dist')
  await build({ root, configFile: false, logLevel: 'silent', build: { outDir, sourcemap: config.build.sourcemap },
    worker: { ...config.worker, rollupOptions: { output: { dir: outDir } } } })
  const assets = join(outDir, 'assets')
  const worker = (await readdir(assets)).find(file => /^worker-.*\.js$/.test(file))
  assert.ok(worker)
  assert.match(await readFile(join(assets, worker), 'utf8'), /sentry-dbid-[\da-f-]{36}/)
  const map = JSON.parse(await readFile(join(assets, worker + '.map'), 'utf8'))
  assert.ok(map.sources.some(source => source.endsWith('/worker.js')))
})
