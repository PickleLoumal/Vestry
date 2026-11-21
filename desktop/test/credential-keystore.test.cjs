const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { createCipheriv, createDecipheriv } = require('node:crypto')
const load = require('./source-module.cjs')

// Synthetic OS-provider double: real encryption, no OS credential creation.
function fixture(t, overrides = {}) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-credential-key-'))
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }))
  const safeStorage = {
    isEncryptionAvailable: () => true,
    getSelectedStorageBackend: () => 'gnome_libsecret',
    encryptString(value) {
      const cipher = createCipheriv('aes-256-gcm', Buffer.alloc(32, 7), Buffer.alloc(12, 2))
      const body = Buffer.concat([cipher.update(value), cipher.final()])
      return Buffer.concat([cipher.getAuthTag(), body])
    },
    decryptString(value) {
      const cipher = createDecipheriv('aes-256-gcm', Buffer.alloc(32, 7), Buffer.alloc(12, 2))
      cipher.setAuthTag(value.subarray(0, 16))
      return Buffer.concat([cipher.update(value.subarray(16)), cipher.final()]).toString()
    },
    ...overrides,
  }
  return { directory, safeStorage, file: path.join(directory, 'chatgpt_credential_key.enc'),
    read: () => load('credential-keystore', { electron: { safeStorage } }).chatGPTCredentialKey(directory) }
}

test('key survives a new module instance and only ciphertext is persisted', t => {
  const f = fixture(t)
  const key = f.read()
  assert.equal(Buffer.from(key, 'base64').length, 32)
  assert.equal(f.read(), key)
  assert.equal(fs.readFileSync(f.file).includes(key), false)
  assert.equal(fs.statSync(f.file).mode & 0o777, 0o600)
  assert.deepEqual(fs.readdirSync(f.directory), ['chatgpt_credential_key.enc'])
})

test('application credentials retain their existing OS-protected key material', t => {
  const f = fixture(t)
  const key = Buffer.alloc(32, 11).toString('base64')
  const file = path.join(f.directory, 'gmail_credential_key.enc')
  const encrypted = f.safeStorage.encryptString(key)
  fs.writeFileSync(file, encrypted, { mode: 0o600 })
  const read = () => load('credential-keystore', { electron: { safeStorage: f.safeStorage } })
    .applicationCredentialKey(f.directory)
  assert.equal(read(), key)
  assert.equal(read(), key)
  assert.deepEqual(fs.readFileSync(file), encrypted)
  assert.deepEqual(fs.readdirSync(f.directory), ['gmail_credential_key.enc'])
})

test('unavailable encryption never creates a file or a fallback key', t => {
  const f = fixture(t, { isEncryptionAvailable: () => false })
  assert.equal(f.read(), '')
  assert.deepEqual(fs.readdirSync(f.directory), [])
})

test('Linux basic_text does not count as protected credential storage', { skip: process.platform !== 'linux' }, t => {
  const f = fixture(t, { getSelectedStorageBackend: () => 'basic_text' })
  assert.equal(f.read(), '')
  assert.deepEqual(fs.readdirSync(f.directory), [])
})

test('denied keychain and damaged ciphertext are preserved, never replaced', t => {
  const f = fixture(t)
  const key = f.read()
  const original = fs.readFileSync(f.file)
  const decrypt = f.safeStorage.decryptString
  f.safeStorage.decryptString = () => { throw Error('synthetic denial') }
  assert.equal(f.read(), '')
  assert.deepEqual(fs.readFileSync(f.file), original)
  f.safeStorage.decryptString = decrypt
  assert.equal(f.read(), key)
  fs.writeFileSync(f.file, 'damaged')
  assert.equal(f.read(), '')
  assert.equal(fs.readFileSync(f.file, 'utf8'), 'damaged')
})

test('symlinks cannot redirect credential-key reads or writes', t => {
  const f = fixture(t)
  const target = path.join(f.directory, 'unrelated')
  fs.writeFileSync(target, 'preserve')
  fs.symlinkSync(target, f.file)
  assert.equal(f.read(), '')
  assert.equal(fs.readFileSync(target, 'utf8'), 'preserve')
})
