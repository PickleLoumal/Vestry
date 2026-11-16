import { safeStorage } from 'electron'
import { randomBytes } from 'node:crypto'
import * as fs from 'node:fs'
import * as path from 'node:path'

// Main process only. This wrapping key is deliberately excluded from portable
// backups and from renderer IPC. Credential records contain only AES-GCM ciphertext.
export function chatGPTCredentialKey(dataHome: string): string {
  return credentialKey(dataHome, 'chatgpt_credential_key.enc')
}

export function applicationCredentialKey(dataHome: string): string {
  // This OS-protected slot already wraps installed account credentials. Its
  // filename is a persistent identity; changing it would replace their key.
  return credentialKey(dataHome, 'gmail_credential_key.enc')
}

function credentialKey(dataHome: string, filename: string): string {
  try {
    if (!safeStorage.isEncryptionAvailable()) return ''
    // Electron's Linux basic_text backend provides no OS credential protection.
    if (process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text') return ''
    const file = path.join(dataHome, filename)
    fs.mkdirSync(dataHome, { recursive: true, mode: 0o700 })
    if (!fs.existsSync(file)) {
      const key = randomBytes(32).toString('base64')
      const encrypted = safeStorage.encryptString(key)
      // Publish a complete ciphertext atomically, without replacing another
      // process's key. A failed/corrupt existing key must never be regenerated.
      const temporary = `${file}.${randomBytes(12).toString('hex')}.tmp`
      try {
        fs.writeFileSync(temporary, encrypted, { mode: 0o600, flag: 'wx' })
        try { fs.linkSync(temporary, file) } catch (error) {
          if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error
        }
      } finally {
        fs.rmSync(temporary, { force: true })
      }
    }
    if (!fs.lstatSync(file).isFile()) return ''
    fs.chmodSync(file, 0o600)
    const encrypted = fs.readFileSync(file)
    if (!encrypted.length || encrypted.length > 16_384) return ''
    const key = safeStorage.decryptString(encrypted)
    if (!/^[A-Za-z0-9+/]{43}=$/.test(key) || Buffer.from(key, 'base64').length !== 32) return ''
    return key
  } catch {
    // A locked/denied keychain must disable OAuth while leaving API keys usable.
    // Never log keychain errors: platform error objects can contain secrets.
    return ''
  }
}
