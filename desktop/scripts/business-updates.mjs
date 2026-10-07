import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { gzipSync } from 'node:zlib'
import { fileURLToPath } from 'node:url'
import { Key, Metadata, Root, Signature, Snapshot, Targets, Timestamp, MetaFile, TargetFile } from '@tufjs/models'
import { canonicalize } from '@tufjs/canonical-json'

const here = path.dirname(fileURLToPath(import.meta.url))
export const policy = JSON.parse(fs.readFileSync(path.join(here, '../config/business-update-policy.json')))
export const sha256 = (bytes) => crypto.createHash('sha256').update(bytes).digest('hex')
export function businessPath(name) {
  return name.startsWith('vestry/') && !name.split('/').some(p => !p || p === '.' || p === '..') &&
    !name.includes('\\') && !name.includes('\0') && !name.includes('__pycache__') &&
    policy.extensions.includes(path.posix.extname(name)) &&
    !policy.frozenFiles.includes(name) && !policy.frozenPrefixes.some(p => name.startsWith(p))
}
function git(repo, ...args) { return execFileSync('git', ['-C', repo, ...args], { maxBuffer: policy.maxExpandedBytes }) }
function files(repo, ref) { return git(repo, 'ls-tree', '-r', '--name-only', ref).toString().trim().split('\n') }
function content(repo, ref, name) { return git(repo, 'show', `${ref}:${name}`) }
function frozenContent(repo, ref, name) {
  const bytes = content(repo, ref, name)
  if (name === 'desktop/config/business-update-root.json') {
    const value = JSON.parse(bytes).signed
    // Renewing the same offline trust does not change runtime compatibility.
    delete value.version
    delete value.expires
    return Buffer.from(canonicalize(value))
  }
  if (['desktop/package.json', 'desktop/package-lock.json', 'frontend/src/shared/api/openapi.json'].includes(name)) {
    const value = JSON.parse(bytes)
    delete value.version
    if (value.packages?.['']) delete value.packages[''].version
    if (value.info) delete value.info.version
    return Buffer.from(JSON.stringify(value))
  }
  if (name === 'pyproject.toml') return Buffer.from(bytes.toString().replace(/(\[project\][\s\S]*?\nversion\s*=\s*)"[^"]*"/, '$1"<release>"'))
  if (name === 'uv.lock') return Buffer.from(bytes.toString().replace(/(\[\[package\]\]\nname = "vestry"\nversion = )"[^"]*"/, '$1"<release>"'))
  return bytes
}
export function contract(repo, ref, appVersion) {
  const names = files(repo, ref)
  const frozen = names.filter(n => policy.frozenFiles.includes(n) || policy.frozenPrefixes.some(p => n.startsWith(p)))
  return {
    format: policy.format, appVersion, baseSha: git(repo, 'rev-parse', ref).toString().trim(),
    frozenFingerprint: sha256(Buffer.from(JSON.stringify(frozen.map(n => [n, sha256(frozenContent(repo, ref, n))])))),
  }
}
export function buildPackage(repo, baseRef, sourceRef, appVersion) {
  const baseline = contract(repo, baseRef, appVersion)
  const current = contract(repo, sourceRef, appVersion)
  if (baseline.frozenFingerprint !== current.frozenFingerprint) throw new Error('Runtime, renderer, dependencies or database schema changed: use a full desktop release')
  const changed = git(repo, 'diff', '--name-only', baseRef, sourceRef, '--', 'vestry/').toString().trim().split('\n').filter(Boolean)
  if (changed.some(name => !businessPath(name))) throw new Error('A non-business resource changed: use a full desktop release')
  if (current.baseSha !== baseline.baseSha) {
    const python = process.env.VESTRY_BUSINESS_VALIDATION_PYTHON || path.join(repo, 'venv/bin/python')
    execFileSync(python, [path.join(here, 'check-business-api.py'), repo, baseRef, sourceRef], { stdio: ['ignore', 'pipe', 'pipe'], timeout: 250_000 })
  }
  const sourceSha = current.baseSha
  const snapshot = Object.fromEntries(files(repo, sourceRef).filter(businessPath).map(name => {
    const blob = content(repo, sourceRef, name)
    const value = blob.toString('utf8')
    if (!Buffer.from(value).equals(blob)) throw new Error(`Non-text business file: ${name}`)
    return [name, value]
  }))
  const data = Buffer.from(JSON.stringify({ ...baseline, sourceSha, files: snapshot }))
  if (data.length > policy.maxExpandedBytes) throw new Error('Business package exceeds expanded size limit')
  const packed = gzipSync(data, { level: 9 })
  if (packed.length > policy.maxCompressedBytes) throw new Error('Business package exceeds download size limit')
  return { packed, sourceSha, contract: baseline }
}
function opts(version, days) { return { version, specVersion: '1.0.31', expires: new Date(Date.now() + days * 86400000).toISOString() } }
function loadKey(file) {
  const pem = fs.readFileSync(file)
  const key = crypto.createPrivateKey(pem)
  const publicHex = Buffer.from(crypto.createPublicKey(key).export({ format: 'jwk' }).x, 'base64url').toString('hex')
  const id = sha256(Buffer.from(canonicalize({ keytype: 'ed25519', scheme: 'ed25519', keyval: { public: publicHex } })))
  return { id, key, public: new Key({ keyID: id, keyType: 'ed25519', scheme: 'ed25519', keyVal: { public: publicHex } }) }
}
function signed(value, signer) {
  const metadata = new Metadata(value)
  metadata.sign(data => new Signature({ keyID: signer.id, sig: crypto.sign(null, data, signer.key).toString('hex') }))
  return Buffer.from(JSON.stringify(metadata.toJSON()))
}
export function initializeKeys(keyDir, rootFile) {
  if (fs.existsSync(rootFile)) throw new Error('Trust root already exists; do not silently replace installed trust')
  fs.mkdirSync(keyDir, { recursive: true, mode: 0o700 })
  const root = new Root({ ...opts(1, 365), consistentSnapshot: true })
  for (const role of ['root', 'targets', 'snapshot', 'timestamp']) {
    const file = path.join(keyDir, `${role}.pem`)
    if (fs.existsSync(file)) throw new Error(`Refusing to overwrite ${role} key`)
    const pair = crypto.generateKeyPairSync('ed25519')
    fs.writeFileSync(file, pair.privateKey.export({ type: 'pkcs8', format: 'pem' }), { mode: 0o600 })
    root.addKey(loadKey(file).public, role)
  }
  fs.writeFileSync(rootFile, signed(root, loadKey(path.join(keyDir, 'root.pem'))))
}
export function renewRoot(rootFile, keyDir, output) {
  const previous = Metadata.fromJSON('root', JSON.parse(fs.readFileSync(rootFile)))
  const next = Metadata.fromJSON('root', previous.toJSON())
  next.signed.version += 1
  next.signed.expires = opts(next.signed.version, 365).expires
  const bytes = signed(next.signed, loadKey(path.join(keyDir, 'root.pem')))
  const verified = Metadata.fromJSON('root', JSON.parse(bytes))
  previous.verifyDelegate('root', verified)
  verified.verifyDelegate('root', verified)
  fs.writeFileSync(output, bytes)
}
export function publishMetadata(output, rootFile, keyDir, packed, appVersion, sourceSha, version) {
  if (!Number.isSafeInteger(version) || version < 1) throw new Error('Metadata version must be a positive integer')
  fs.mkdirSync(output, { recursive: true })
  const rootBytes = fs.readFileSync(rootFile)
  const root = Metadata.fromJSON('root', JSON.parse(rootBytes))
  if (root.signed.isExpired()) throw new Error('Renew the offline trust root before publishing')
  const roles = Object.fromEntries(['targets', 'snapshot', 'timestamp'].map(role => [role, loadKey(path.join(keyDir, `${role}.pem`))]))
  const digest = sha256(packed)
  // One TUF repository per app version/channel; hashed target filenames are immutable.
  const targetName = 'business.json.gz'
  const target = new TargetFile({ path: targetName, length: packed.length, hashes: { sha256: digest }, unrecognizedFields: { custom: { appVersion, sourceSha } } })
  const targets = signed(new Targets({ ...opts(version, 365), targets: { [targetName]: target } }), roles.targets)
  const snapshot = signed(new Snapshot({ ...opts(version, 7), meta: { 'targets.json': new MetaFile({ version, length: targets.length, hashes: { sha256: sha256(targets) } }) } }), roles.snapshot)
  const timestamp = signed(new Timestamp({ ...opts(version, 2), snapshotMeta: new MetaFile({ version, length: snapshot.length, hashes: { sha256: sha256(snapshot) } }) }), roles.timestamp)
  for (const [role, bytes] of [['targets', targets], ['snapshot', snapshot], ['timestamp', timestamp]]) {
    root.verifyDelegate(role, Metadata.fromJSON(role, JSON.parse(bytes)))
  }
  fs.writeFileSync(path.join(output, `${digest}.${targetName}`), packed)
  fs.writeFileSync(path.join(output, `${version}.targets.json`), targets)
  fs.writeFileSync(path.join(output, `${version}.snapshot.json`), snapshot)
  fs.writeFileSync(path.join(output, 'timestamp.json'), timestamp)
  fs.writeFileSync(path.join(output, `${root.signed.version}.root.json`), rootBytes)
  return digest
}

export async function refreshFreshness(repositoryUrl, output, rootFile, keyDir, version) {
  const root = Metadata.fromJSON('root', JSON.parse(fs.readFileSync(rootFile)))
  if (root.signed.isExpired()) throw new Error('Rotate the offline trust root before it expires')
  const read = async name => {
    const response = await fetch(new URL(name, repositoryUrl), { signal: AbortSignal.timeout(15_000) })
    if (!response.ok) throw new Error(`Cannot refresh ${name}: ${response.status}`)
    const bytes = Buffer.from(await response.arrayBuffer())
    if (bytes.length > 2_000_000) throw new Error('Oversized freshness metadata')
    return bytes
  }
  const oldTimestamp = Metadata.fromJSON('timestamp', JSON.parse(await read('timestamp.json')))
  root.verifyDelegate('timestamp', oldTimestamp)
  const oldVersion = oldTimestamp.signed.snapshotMeta.version
  if (!Number.isSafeInteger(oldVersion) || oldVersion < 1 || version <= oldTimestamp.signed.version) throw new Error('Freshness version must increase')
  const bytes = await read(`${oldVersion}.snapshot.json`)
  oldTimestamp.signed.snapshotMeta.verify(bytes)
  const oldSnapshot = Metadata.fromJSON('snapshot', JSON.parse(bytes))
  root.verifyDelegate('snapshot', oldSnapshot)
  if (oldSnapshot.signed.version !== oldVersion) throw new Error('Snapshot version mismatch')
  // Keep targets signatures and versions untouched. Freshness credentials cannot authorize code.
  const snapshot = signed(new Snapshot({ ...opts(version, 7), meta: oldSnapshot.signed.meta }), loadKey(path.join(keyDir, 'snapshot.pem')))
  const timestamp = signed(new Timestamp({ ...opts(version, 2), snapshotMeta: new MetaFile({ version, length: snapshot.length, hashes: { sha256: sha256(snapshot) } }) }), loadKey(path.join(keyDir, 'timestamp.pem')))
  root.verifyDelegate('snapshot', Metadata.fromJSON('snapshot', JSON.parse(snapshot)))
  root.verifyDelegate('timestamp', Metadata.fromJSON('timestamp', JSON.parse(timestamp)))
  fs.mkdirSync(output, { recursive: true })
  fs.writeFileSync(path.join(output, `${version}.snapshot.json`), snapshot)
  fs.writeFileSync(path.join(output, 'timestamp.json'), timestamp)
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [command, ...args] = process.argv.slice(2)
  if (command === 'init') initializeKeys(...args)
  else if (command === 'renew-root') renewRoot(...args)
  else if (command === 'refresh') {
    const [url, output, root, keys, version] = args
    await refreshFreshness(url, output, root, keys, Number(version))
  }
  else if (command === 'contract') {
    const [repo, ref, appVersion, out] = args
    fs.writeFileSync(out, JSON.stringify(contract(repo, ref, appVersion)))
  } else if (command === 'publish') {
    const [repo, base, source, appVersion, output, root, keys, version] = args
    const result = buildPackage(repo, base, source, appVersion)
    const digest = publishMetadata(output, root, keys, result.packed, appVersion, result.sourceSha, Number(version))
    console.log(JSON.stringify({ sourceSha: result.sourceSha, digest, bytes: result.packed.length }))
  } else throw new Error('Expected init, renew-root, refresh, contract, or publish')
}
