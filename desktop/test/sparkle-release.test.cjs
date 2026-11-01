const assert = require('node:assert/strict')
const test = require('node:test')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { execFileSync } = require('node:child_process')

const signing = () => {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519')
  const bytes = Buffer.from('immutable candidate archive')
  return { bytes, publicKey: publicKey.export({ type: 'spki', format: 'der' }).subarray(-32).toString('base64'),
    signature: crypto.sign(null, bytes, privateKey).toString('base64') }
}

test('appcast carries native Markdown, exact archive signature and percentage rollout without corrupting XML', async () => {
  const { renderSparkleAppcast } = await import('../scripts/prepare-sparkle-appcast.mjs')
  const { signature } = signing()
  const notes = '# 更新\n\nA & B <tag> "quotes" and ]]>.'
  const xml = renderSparkleAppcast({ version: '0.5.1', url: 'https://example.com/archive.zip?a=1&b=2',
    length: 42, signature, notes, rollout: 35, date: '2026-11-01T00:00:00Z' })
  const parsed = JSON.parse(execFileSync('python3', ['-c', `import sys,json,xml.etree.ElementTree as E
r=E.fromstring(sys.stdin.read()); i=r.find('channel/item'); ns='{http://www.andymatuschak.org/xml-namespaces/sparkle}'
print(json.dumps({'notes':i.find('description').text,'format':i.find('description').get(ns+'format'),'signature':i.find('enclosure').get(ns+'edSignature'),'url':i.find('enclosure').get('url'),'rollout':i.find('{https://vestry.app/xml-namespaces/updates}rolloutPercentage').text}))`], { input: xml, encoding: 'utf8' }))
  assert.deepEqual(parsed, { notes, format: 'markdown', signature, url: 'https://example.com/archive.zip?a=1&b=2', rollout: '35' })
  assert.throws(() => renderSparkleAppcast({ version: '0.5.1', length: 42, signature, rollout: 101 }), /rollout/)
})

test('archive verification rejects changed bytes and a mismatched embedded public key', async () => {
  const { verifyArchiveSignature } = await import('../scripts/prepare-sparkle-appcast.mjs')
  const value = signing()
  verifyArchiveSignature(value.bytes, value.signature, value.publicKey)
  assert.throws(() => verifyArchiveSignature(Buffer.from('tampered'), value.signature, value.publicKey), /signature/)
  assert.throws(() => verifyArchiveSignature(value.bytes, value.signature, signing().publicKey), /signature/)
})

test('signing scan includes Sparkle XPC service resource seals, not only their Mach-O executables', async t => {
  const { discoverSignTargets } = require('../scripts/sign-macos.cjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sparkle-sign-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  const framework = path.join(root, 'Sparkle.framework')
  const xpc = path.join(framework, 'Versions/B/XPCServices/Installer.xpc')
  const executable = path.join(xpc, 'Contents/MacOS/Installer')
  fs.mkdirSync(path.dirname(executable), { recursive: true })
  fs.writeFileSync(executable, Buffer.from('cffaedfe00000000', 'hex'))
  const scan = await discoverSignTargets(root)
  assert.deepEqual(new Set(scan.targets), new Set([framework, xpc, executable]))
})

test('afterPack embeds the production key and channel before signing and refuses missing native resources', async t => {
  if (process.platform !== 'darwin') return t.skip('plutil is a macOS packaging tool')
  const configure = require('../scripts/configure-sparkle.cjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sparkle-config-'))
  const previous = { key: process.env.SPARKLE_PUBLIC_KEY, channel: process.env.RELEASE_CHANNEL }
  t.after(() => {
    for (const [key, value] of [['SPARKLE_PUBLIC_KEY', previous.key], ['RELEASE_CHANNEL', previous.channel]]) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value
    }
    fs.rmSync(root, { recursive: true, force: true })
  })
  const app = path.join(root, 'Vestry.app')
  const context = { electronPlatformName: 'darwin', appOutDir: root, packager: { appInfo: { productFilename: 'Vestry' } } }
  delete process.env.SPARKLE_PUBLIC_KEY
  await assert.rejects(configure(context), /PUBLIC_KEY/)
  process.env.SPARKLE_PUBLIC_KEY = signing().publicKey
  process.env.RELEASE_CHANNEL = 'stable'
  await assert.rejects(configure(context), /Missing Sparkle/)
  for (const name of ['Contents/Resources/native/vestry-sparkle.node', 'Contents/Frameworks/Sparkle.framework/Sparkle']) {
    const file = path.join(app, name); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, '')
  }
  const plist = path.join(app, 'Contents/Info.plist')
  fs.writeFileSync(plist, '<?xml version="1.0"?><plist version="1.0"><dict/></plist>')
  await configure(context)
  const read = key => execFileSync('plutil', ['-extract', key, 'raw', '-o', '-', plist], { encoding: 'utf8' }).trim()
  assert.equal(read('SUPublicEDKey'), process.env.SPARKLE_PUBLIC_KEY)
  assert.match(read('SUFeedURL'), /channel-stable\/appcast.xml$/)
  assert.equal(read('SUScheduledCheckInterval'), '3600')
})
