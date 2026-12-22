import fs from 'node:fs'
import path from 'node:path'
import { createPublicKey, verify } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { load } = require('js-yaml')
const { DOMParser, XMLSerializer } = require('@xmldom/xmldom')
const sparkleNS = 'http://www.andymatuschak.org/xml-namespaces/sparkle'
const vestryNS = 'https://vestry.app/xml-namespaces/updates'

export function releaseItem(version, rollout) {
  if (!/^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(version)) throw new Error('Invalid appcast version')
  if (!Number.isInteger(rollout) || rollout < 1 || rollout > 100) throw new Error('Invalid rollout percentage')
  // generate_appcast preserves application-specific elements on the existing version.
  return `<rss version="2.0" xmlns:sparkle="${sparkleNS}" xmlns:vestry="${vestryNS}"><channel><title>Vestry</title><item><sparkle:version>${version}</sparkle:version><vestry:rolloutPercentage>${rollout}</vestry:rolloutPercentage></item></channel></rss>`
}

export function verifyArchiveSignature(bytes, signature, publicKey) {
  const raw = Buffer.from(publicKey, 'base64')
  if (raw.length !== 32) throw new Error('Invalid Sparkle public key')
  const key = createPublicKey({ key: Buffer.concat([Buffer.from('302a300506032b6570032100', 'hex'), raw]), type: 'spki', format: 'der' })
  if (!verify(null, bytes, key, Buffer.from(signature, 'base64'))) throw new Error('Sparkle archive signature does not match the embedded public key')
}

export function releaseEnclosures(xml, version, rollout, notes) {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  const items = Array.from(doc.getElementsByTagName('item'))
  if (items.length !== 1 || items[0].getElementsByTagNameNS(sparkleNS, 'version')[0]?.textContent !== version) {
    throw new Error('Appcast does not describe the expected release')
  }
  if (Number(items[0].getElementsByTagNameNS(vestryNS, 'rolloutPercentage')[0]?.textContent) !== rollout) {
    throw new Error('Appcast rollout differs from the release manifest')
  }
  const description = items[0].getElementsByTagName('description')[0]
  if (notes && (description?.textContent.trim() !== notes.trim() || description.getAttributeNS(sparkleNS, 'format') !== 'markdown')) {
    throw new Error('Generated appcast lost its Markdown release notes')
  }
  return Array.from(items[0].getElementsByTagName('enclosure'))
}

export function localUpdateFeed(xml, baseUrl) {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  const deltas = new Map()
  for (const entry of Array.from(doc.getElementsByTagName('enclosure'))) {
    const name = path.basename(new URL(entry.getAttribute('url')).pathname)
    entry.setAttribute('url', new URL(name, baseUrl).href)
    const from = entry.getAttributeNS(sparkleNS, 'deltaFrom')
    if (from) deltas.set(from, name)
  }
  const rollout = doc.getElementsByTagNameNS(vestryNS, 'rolloutPercentage')[0]
  if (rollout) rollout.textContent = '100'
  return { xml: new XMLSerializer().serializeToString(doc), deltas }
}

function prepareSparkleAppcast(manifestFile, app, generator, repository, probe) {
  const manifest = load(fs.readFileSync(manifestFile, 'utf8'))
  const { version, stagingPercentage: rollout } = manifest
  const archive = manifest.files.find(file => file.url.endsWith('.zip')).url
  const releaseDir = path.dirname(manifestFile)
  const prefix = `https://github.com/${repository}/releases/download/v${version}/`
  const old = JSON.parse(fs.readFileSync(path.join(probe, 'baseline.json'), 'utf8'))
  const plist = path.join(app, 'Contents/Info.plist')
  const readPlist = key => execFileSync('plutil', ['-extract', key, 'raw', '-o', '-', plist], { encoding: 'utf8' }).trim()
  if (readPlist('CFBundleVersion') !== version) throw new Error('Sparkle application version mismatch')
  const publicKey = readPlist('SUPublicEDKey')
  function verifyFeed(input, feed) {
    const entries = releaseEnclosures(fs.readFileSync(feed, 'utf8'), version, rollout, manifest.releaseNotes)
    if (!entries.some(entry => entry.getAttribute('url') === prefix + archive)) throw new Error('Missing full Sparkle update')
    for (const entry of entries) {
      const url = entry.getAttribute('url')
      const name = path.basename(new URL(url).pathname)
      if (url !== prefix + name) throw new Error('Unexpected update asset URL')
      const bytes = fs.readFileSync(path.join(input, name))
      if (bytes.length !== Number(entry.getAttribute('length'))) throw new Error('Sparkle enclosure size mismatch')
      verifyArchiveSignature(bytes, entry.getAttributeNS(sparkleNS, 'edSignature'), publicKey)
      if (entry.getAttributeNS(sparkleNS, 'deltaFrom')) {
        if (entry.getAttributeNS(sparkleNS, 'deltaFrom') !== old.oldVersion) throw new Error('Unexpected Sparkle delta baseline')
        if (input !== releaseDir) fs.copyFileSync(path.join(input, name), path.join(releaseDir, name), fs.constants.COPYFILE_FICLONE)
        console.log(`Sparkle delta ${old.oldVersion} -> ${version}: ${bytes.length} bytes`)
      }
    }
  }
  if (process.env.VESTRY_REUSE_PACKAGES === 'true') {
    return verifyFeed(releaseDir, path.join(releaseDir, 'appcast.xml'))
  }
  const input = fs.mkdtempSync(path.join(probe, 'sparkle-'))
  const feed = path.join(input, 'appcast.xml')
  try {
    for (const src of [path.join(probe, 'artifacts', old.oldZip), path.join(releaseDir, archive)]) {
      fs.copyFileSync(src, path.join(input, path.basename(src)), fs.constants.COPYFILE_FICLONE)
    }
    fs.writeFileSync(feed, releaseItem(version, rollout))
    fs.writeFileSync(path.join(input, path.parse(archive).name + '.md'), manifest.releaseNotes ?? '')
    const { SPARKLE_PRIVATE_KEY, ...env } = process.env
    // Discard extracted bundles with this probe, including on same-version rebuilds.
    env.CFFIXED_USER_HOME = path.join(input, 'home')
    fs.mkdirSync(path.join(env.CFFIXED_USER_HOME, 'Library', 'Caches'), { recursive: true })
    execFileSync(generator, ['--ed-key-file', '-', '--versions', version, '--maximum-versions', '1',
      '--maximum-deltas', '1', '--download-url-prefix', prefix, '--embed-release-notes', input],
      { env, input: SPARKLE_PRIVATE_KEY.trim() + '\n', stdio: ['pipe', 'inherit', 'inherit'] })
    verifyFeed(input, feed)
    fs.copyFileSync(feed, path.join(releaseDir, 'appcast.xml'))
  } finally {
    fs.rmSync(input, { recursive: true, force: true })
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  prepareSparkleAppcast(...process.argv.slice(2))
}
