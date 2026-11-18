// The upgrade drill needs the exact published ZIP even when a runner loses
// a long CDN connection. The channel manifest authenticates the assembled file.
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'

const rangeSize = 2 * 1024 * 1024

export function fetchPublishedZip(url, destination, cache, { size, sha512 }) {
  if (!Number.isSafeInteger(size) || size <= 0 || !/^[A-Za-z0-9+/]{86}==$/.test(sha512)) {
    throw new Error('Published baseline has no ZIP integrity metadata')
  }
  const directory = path.join(cache, Buffer.from(sha512, 'base64').toString('hex'))
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 })
  const parts = []
  for (let start = 0; start < size; start += rangeSize) {
    const length = Math.min(rangeSize, size - start)
    parts.push({ file: path.join(directory, String(start)), start, length })
  }
  const missing = parts.filter(p => fs.statSync(p.file, { throwIfNoEntry: false })?.size !== p.length)
  if (missing.length) {
    // Resolve GitHub's expiring redirect once per invocation. Keep it in memory.
    const asset = execFileSync('curl', ['--proto', '=https', '-fsSIL', '--retry', '3',
      '--max-time', '60', '-o', '/dev/null', '-w', '%{url_effective}', url], { encoding: 'utf8' }).trim()
    const input = missing.map(({ file, start, length }) => [
      'proto = "=https"', 'fail', 'silent', 'show-error', 'location', 'retry = 3', 'retry-all-errors',
      'connect-timeout = 15', 'max-time = 90', 'speed-limit = 1024', 'speed-time = 25',
      `max-filesize = ${length}`, `range = "${start}-${start + length - 1}"`,
      `output = ${JSON.stringify(file)}`, `url = ${JSON.stringify(asset)}`,
    ].join('\n')).join('\nnext\n')
    console.log(`Fetching ${missing.length} of ${parts.length} published ZIP ranges`)
    execFileSync('curl', ['--parallel', '--parallel-max', '8', '--fail-early', '--config', '-'],
      { input, stdio: ['pipe', 'inherit', 'inherit'] })
  }

  const hash = createHash('sha512')
  const pending = destination + '.partial'
  const fd = fs.openSync(pending, 'w', 0o600)
  try {
    for (const { file, length } of parts) {
      const bytes = fs.readFileSync(file)
      if (bytes.length !== length) throw new Error('Incomplete published ZIP range')
      hash.update(bytes)
      fs.writeFileSync(fd, bytes)
    }
  } finally {
    fs.closeSync(fd)
  }
  if (hash.digest('base64') !== sha512) {
    fs.rmSync(pending)
    fs.rmSync(directory, { recursive: true })
    throw new Error('Published baseline ZIP does not match its manifest')
  }
  fs.renameSync(pending, destination)
  return directory
}
