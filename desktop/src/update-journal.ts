import * as fs from 'node:fs'

export function recordPreparedUpdate(file: string, version: string): void {
  const temp = `${file}.tmp`
  fs.writeFileSync(temp, JSON.stringify({ version, preparedAt: new Date().toISOString() }), { mode: 0o600 })
  fs.renameSync(temp, file)
}

/** Confirm only after the actual new bundle and its backend have become ready. */
export function confirmUpdateBoot(file: string, version: string): boolean {
  try {
    const pending = JSON.parse(fs.readFileSync(file, 'utf8'))
    if (pending.version !== version) return false
    fs.unlinkSync(file)
    return true
  } catch { return false }
}
