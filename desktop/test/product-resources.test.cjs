const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { execFileSync } = require('node:child_process')
const { pathToFileURL } = require('node:url')
const test = require('node:test')

test('desktop renderer copy keeps product assets and removes development and stale preview files', async () => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-product-resources-'))
  try {
    const source = path.join(temporary, 'dist')
    const resources = path.join(temporary, 'resources')
    const target = path.join(resources, 'frontend')
    const put = (root, file) => {
      fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true })
      fs.writeFileSync(path.join(root, file), 'fixture')
    }
    const product = ['index.html', 'assets/chat.js', 'card-art/card.webp', 'codex-migration/renderer.html', 'licenses/Niconne-OFL.txt']
    const development = ['brand-motion/currency-particles/index.html', 'dot-ui/frame.html', 'previews/demo.html', 'src/demo.js', 'node_modules/demo.js', 'vite.svg', 'assets/chat.js.map', '.DS_Store']
    for (const file of [...product, ...development]) put(source, file)
    for (const file of [...development, 'old.js']) put(target, file)
    execFileSync('bash', [path.join(__dirname, '../scripts/copy-product-frontend.sh'), source, target])
    for (const file of product) assert.equal(fs.existsSync(path.join(target, file)), true, file)
    for (const file of [...development, 'old.js']) assert.equal(fs.existsSync(path.join(target, file)), false, file)
    const { auditProductResources } = await import(pathToFileURL(path.join(__dirname, '../scripts/audit-product-resources.mjs')))
    assert.equal(auditProductResources(resources).status, 'passed')
    put(resources, 'backend/tests/test_fixture.py')
    assert.throws(() => auditProductResources(resources), /backend\/tests/)
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true })
  }
})
