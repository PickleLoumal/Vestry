// The upgrade drill needs the exact published ZIP even when a runner loses
// a long CDN connection. The channel manifest authenticates the assembled file.
import { execFileSync, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'

const rangeSize = 2 * 1024 * 1024

export async function archiveDigest(file) {
  const hash = createHash('sha512')
  for await (const chunk of fs.createReadStream(file)) hash.update(chunk)
  return hash.digest('base64')
}

export async function fetchPublishedZip(url, destination, cache, { size, sha512 }, previousArchive) {
  if (!Number.isSafeInteger(size) || size <= 0 || !/^[A-Za-z0-9+/]{86}==$/.test(sha512)) {
    throw new Error('Published baseline has no ZIP integrity metadata')
  }
  const directory = path.join(cache, Buffer.from(sha512, 'base64').toString('hex'))
  if (fs.statSync(destination, { throwIfNoEntry: false })?.size === size) {
    if (await archiveDigest(destination) === sha512) return directory
    throw new Error('Prepared baseline ZIP does not match its published manifest')
  }
  if (previousArchive && fs.statSync(previousArchive, { throwIfNoEntry: false })?.size === size) {
    fs.copyFileSync(previousArchive, destination, fs.constants.COPYFILE_FICLONE)
    if (await archiveDigest(destination) === sha512) {
      console.log('Verified previous channel archive from the release volume')
      return directory
    }
    fs.unlinkSync(destination)
  }
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 })
  const parts = []
  for (let start = 0; start < size; start += rangeSize) {
    const length = Math.min(rangeSize, size - start)
    parts.push({ file: path.join(directory, String(start)), start, length })
  }
  const incomplete = () => parts.filter(p => fs.statSync(p.file, { throwIfNoEntry: false })?.size !== p.length)
  let missing = incomplete()
  for (let pass = 1; missing.length && pass <= 3; pass++) {
    // A fresh redirect each pass avoids retaining GitHub's signed CDN URL.
    const asset = execFileSync('curl', ['--proto', '=https', '-fsSIL', '--retry', '3',
      '--max-time', '60', '-o', '/dev/null', '-w', '%{url_effective}', url], { encoding: 'utf8' }).trim()
    const input = missing.map(({ file, start, length }) => [
      'proto = "=https"', 'fail', 'silent', 'show-error', 'location',
      'connect-timeout = 20', 'max-time = 120', 'speed-limit = 1', 'speed-time = 45',
      `max-filesize = ${length}`, `range = "${start}-${start + length - 1}"`,
      `write-out = "Range ${start}: HTTP %{response_code}, %{size_download} bytes in %{time_total}s\\n"`,
      `output = ${JSON.stringify(file)}`, `url = ${JSON.stringify(asset)}`,
    ].join('\n')).join('\nnext\n')
    console.log(`Fetching ${missing.length} of ${parts.length} published ZIP ranges`)
    // Let healthy transfers finish even if one connection fails. Curl's final
    // exit code describes a transfer, so derive completion from the range files.
    const result = spawnSync('curl', ['--parallel', '--parallel-immediate', '--parallel-max', '8', '--config', '-'],
      { input, stdio: ['pipe', 'inherit', 'inherit'] })
    if (result.error) throw result.error
    if (result.signal) throw new Error(`Published ZIP transfer interrupted by ${result.signal}`)
    missing = incomplete()
    console.log(`Published ZIP cache contains ${parts.length - missing.length}/${parts.length} complete ranges`)
  }
  if (missing.length) throw new Error(`Published baseline still needs ${missing.length} of ${parts.length} ranges`)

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
  // A retry after a failed publication still needs the *published* ZIP.
  if (previousArchive) {
    const temporary = previousArchive + '.' + process.pid
    try {
      fs.copyFileSync(destination, temporary, fs.constants.COPYFILE_FICLONE)
      fs.renameSync(temporary, previousArchive)
    } catch (error) {
      console.warn('Could not cache the published baseline:', error.message)
    }
  }
  return directory
}
