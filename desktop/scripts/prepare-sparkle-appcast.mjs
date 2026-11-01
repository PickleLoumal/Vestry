import fs from 'node:fs'
import path from 'node:path'
import { createPublicKey, verify } from 'node:crypto'
import { spawnSync, execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const require = createRequire(import.meta.url)
const { load } = require('js-yaml')

const xml = value => String(value).replace(/[<>&"']/g, char => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' })[char])

export function renderSparkleAppcast({ version, url, length, signature, notes, rollout, date }) {
  if (!/^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(version)) throw new Error('Invalid appcast version')
  if (!Number.isInteger(rollout) || rollout < 1 || rollout > 100) throw new Error('Invalid rollout percentage')
  if (!Number.isSafeInteger(length) || length <= 0 || !/^[A-Za-z0-9+/]{86}==$/.test(signature)) throw new Error('Invalid signed archive metadata')
  return `<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" xmlns:vestry="https://vestry.app/xml-namespaces/updates">
  <channel>
    <title>Vestry</title>
    <item>
      <title>Vestry ${xml(version)}</title>
      <pubDate>${xml(new Date(date).toUTCString())}</pubDate>
      <sparkle:version>${xml(version)}</sparkle:version>
      <sparkle:shortVersionString>${xml(version)}</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>12.0</sparkle:minimumSystemVersion>
      <vestry:rolloutPercentage>${rollout}</vestry:rolloutPercentage>
      <description sparkle:format="markdown">${xml(notes)}</description>
      <enclosure url="${xml(url)}" length="${length}" type="application/octet-stream" sparkle:edSignature="${xml(signature)}" />
    </item>
  </channel>
</rss>
`
}

export function verifyArchiveSignature(bytes, signature, publicKey) {
  const raw = Buffer.from(publicKey, 'base64')
  if (raw.length !== 32) throw new Error('Invalid Sparkle public key')
  const key = createPublicKey({ key: Buffer.concat([Buffer.from('302a300506032b6570032100', 'hex'), raw]), type: 'spki', format: 'der' })
  if (!verify(null, bytes, key, Buffer.from(signature, 'base64'))) throw new Error('Sparkle archive signature does not match the embedded public key')
}

export function prepareSparkleAppcast(manifestFile, app, signTool, repository, privateKey) {
  if (!/^[\w.-]+\/[\w.-]+$/.test(repository)) throw new Error('Invalid release repository')
  if (!privateKey?.trim()) throw new Error('SPARKLE_PRIVATE_KEY is required to sign Sparkle updates')
  const manifest = load(fs.readFileSync(manifestFile, 'utf8'))
  const entry = manifest.files?.find(file => file.url.endsWith('.zip'))
  if (!entry || path.basename(entry.url) !== entry.url) throw new Error('Expected a release-local ZIP')
  const archive = path.join(path.dirname(manifestFile), entry.url)
  const plist = path.join(app, 'Contents/Info.plist')
  const readPlist = key => execFileSync('plutil', ['-extract', key, 'raw', '-o', '-', plist], { encoding: 'utf8' }).trim()
  const publicKey = readPlist('SUPublicEDKey')
  if (readPlist('CFBundleVersion') !== manifest.version) throw new Error('Sparkle appcast version must match CFBundleVersion')
  const env = { ...process.env }; delete env.SPARKLE_PRIVATE_KEY
  const signed = spawnSync(signTool, ['--ed-key-file', '-', '-p', archive], { input: privateKey.trim() + '\n', encoding: 'utf8', env })
  if (signed.status !== 0) throw new Error('Sparkle sign_update failed; verify the signing key configuration')
  const signature = signed.stdout.trim()
  const bytes = fs.readFileSync(archive)
  verifyArchiveSignature(bytes, signature, publicKey)
  const output = path.join(path.dirname(manifestFile), 'appcast.xml')
  fs.writeFileSync(output, renderSparkleAppcast({ version: manifest.version,
    url: `https://github.com/${repository}/releases/download/v${manifest.version}/${encodeURIComponent(entry.url)}`,
    length: bytes.length, signature, notes: manifest.releaseNotes ?? '', rollout: manifest.stagingPercentage ?? 100,
    date: manifest.releaseDate }))
  return output
}
if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const [manifest, app, signTool, repository] = process.argv.slice(2)
  console.log(prepareSparkleAppcast(manifest, app, signTool, repository, process.env.SPARKLE_PRIVATE_KEY))
}
