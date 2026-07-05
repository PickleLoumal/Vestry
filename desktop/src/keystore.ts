import { app, safeStorage } from 'electron'
import * as fs from 'node:fs'
import * as path from 'node:path'

/**
 * BYOK secret store.
 *
 * Values are encrypted with Electron safeStorage (macOS Keychain-backed)
 * and persisted as base64 ciphertext in userData/secrets.json. Plaintext
 * only ever exists in the main process, and is handed to the Python
 * sidecar via its process environment at spawn time. The renderer can
 * write secrets and observe which ones are set — it can never read them.
 */

export const ALLOWED_SECRET_KEYS = [
  'XAI_API_KEY',
  'GROK_API_KEY',
  'GEMINI_API_KEY',
  'ZAI_API_KEY',
  'VOYAGE_API_KEY',
] as const

export type SecretKey = (typeof ALLOWED_SECRET_KEYS)[number]

export function isAllowedSecretKey(name: string): name is SecretKey {
  return (ALLOWED_SECRET_KEYS as readonly string[]).includes(name)
}

function secretsFile(): string {
  return path.join(app.getPath('userData'), 'secrets.json')
}

function readCiphertexts(): Record<string, string> {
  try {
    return JSON.parse(fs.readFileSync(secretsFile(), 'utf-8')) as Record<string, string>
  } catch {
    return {}
  }
}

function writeCiphertexts(data: Record<string, string>): void {
  fs.mkdirSync(path.dirname(secretsFile()), { recursive: true })
  fs.writeFileSync(secretsFile(), JSON.stringify(data, null, 2), { mode: 0o600 })
}

export function setSecret(name: SecretKey, value: string): void {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error('safeStorage encryption is unavailable on this system')
  }
  const store = readCiphertexts()
  store[name] = safeStorage.encryptString(value).toString('base64')
  writeCiphertexts(store)
}

export function clearSecret(name: SecretKey): void {
  const store = readCiphertexts()
  delete store[name]
  writeCiphertexts(store)
}

export function getSecretsStatus(): Record<SecretKey, boolean> {
  const store = readCiphertexts()
  const status = {} as Record<SecretKey, boolean>
  for (const key of ALLOWED_SECRET_KEYS) {
    status[key] = typeof store[key] === 'string' && store[key].length > 0
  }
  return status
}

/** Decrypt all stored secrets for sidecar env injection (main process only). */
export function decryptSecretsForEnv(): Partial<Record<SecretKey, string>> {
  const store = readCiphertexts()
  const env: Partial<Record<SecretKey, string>> = {}
  if (!safeStorage.isEncryptionAvailable()) return env
  for (const key of ALLOWED_SECRET_KEYS) {
    const ciphertext = store[key]
    if (!ciphertext) continue
    try {
      env[key] = safeStorage.decryptString(Buffer.from(ciphertext, 'base64'))
    } catch {
      // Keychain entry rotated/lost — treat as unset rather than crash.
    }
  }
  return env
}
