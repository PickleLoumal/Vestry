const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { createHash } = require('node:crypto')

test('the published manifest decides whether cached ranges can become an upgrade baseline', async (t) => {
  const { fetchPublishedZip } = await import('../scripts/fetch-published-zip.mjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-published-baseline-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  const prefix = Buffer.alloc(2 * 1024 * 1024, 11)
  const suffix = Buffer.from('short last range')
  const bytes = Buffer.concat([prefix, suffix])
  const digest = createHash('sha512').update(bytes).digest()
  const entry = { size: bytes.length, sha512: digest.toString('base64') }
  const directory = path.join(root, digest.toString('hex'))
  fs.mkdirSync(directory)
  fs.writeFileSync(path.join(directory, '0'), prefix)
  const tail = path.join(directory, String(prefix.length))
  fs.writeFileSync(tail, suffix)
  const file = path.join(root, 'baseline.zip')
  // Complete persistent ranges must work with the public origin offline.
  const fetch = () => fetchPublishedZip('https://invalid.example', file, root, entry)
  assert.equal(await fetch(), directory)
  assert.deepEqual(fs.readFileSync(file), bytes)
  // The drill revalidates the already prepared file without another download.
  fs.unlinkSync(tail)
  assert.equal(await fetch(), directory)
  fs.writeFileSync(file, Buffer.alloc(bytes.length))
  await assert.rejects(fetch(), /does not match its published manifest/)
  fs.unlinkSync(file)
  fs.writeFileSync(tail, Buffer.alloc(suffix.length))
  await assert.rejects(fetch(), /does not match its manifest/)
  assert.equal(fs.existsSync(file), false)
  assert.equal(fs.existsSync(directory), false)
})

test('a failed range is retried after its siblings finish, without downloading them twice', async t => {
  const https = require('node:https')
  const { execFile, execFileSync } = require('node:child_process')
  const { promisify } = require('node:util')
  const { pathToFileURL } = require('node:url')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-range-failure-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  fs.writeFileSync(path.join(root, 'tls.conf'), '[req]\ndistinguished_name=dn\nx509_extensions=cert\nprompt=no\n[dn]\nCN=localhost\n[cert]\nsubjectAltName=IP:127.0.0.1\nbasicConstraints=CA:TRUE\n')
  execFileSync('openssl', ['req', '-x509', '-nodes', '-newkey', 'rsa:2048', '-days', '1',
    '-config', 'tls.conf', '-keyout', 'key.pem', '-out', 'cert.pem'], { cwd: root, stdio: 'ignore' })

  const block = 2 * 1024 * 1024
  const bytes = Buffer.concat([Buffer.alloc(block, 1), Buffer.alloc(block, 2), Buffer.from('last')])
  const seen = new Map()
  const server = https.createServer({ cert: fs.readFileSync(path.join(root, 'cert.pem')),
    key: fs.readFileSync(path.join(root, 'key.pem')) }, (req, res) => {
    if (req.method === 'HEAD') { res.writeHead(200); res.end(); return }
    const [, start, end] = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range).map(Number)
    seen.set(start, (seen.get(start) || 0) + 1)
    if (start === 0 && seen.get(start) === 1) { res.writeHead(503); res.end(); return }
    res.writeHead(206, { 'Content-Range': `bytes ${start}-${end}/${bytes.length}`, 'Content-Length': end - start + 1 })
    res.end(bytes.subarray(start, end + 1))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  t.after(() => new Promise(resolve => server.close(resolve)))
  const script = pathToFileURL(path.join(__dirname, '../scripts/fetch-published-zip.mjs')).href
  const file = path.join(root, 'baseline.zip')
  const entry = { size: bytes.length, sha512: createHash('sha512').update(bytes).digest('base64') }
  await promisify(execFile)(process.execPath, ['--input-type=module', '-e',
    `import { fetchPublishedZip } from ${JSON.stringify(script)}; await fetchPublishedZip(process.argv[1], process.argv[2], process.argv[3], JSON.parse(process.argv[4]))`,
    `https://127.0.0.1:${server.address().port}/baseline.zip`, file, root, JSON.stringify(entry)],
  { env: { ...process.env, NO_PROXY: '127.0.0.1', no_proxy: '127.0.0.1', CURL_CA_BUNDLE: path.join(root, 'cert.pem') } })
  assert.deepEqual([...seen].sort((a, b) => a[0] - b[0]), [[0, 2], [block, 1], [2 * block, 1]])
  assert.deepEqual(fs.readFileSync(file), bytes)
})

test('the channel archive skips the network only when its bytes match the live manifest', async t => {
  const { fetchPublishedZip } = await import('../scripts/fetch-published-zip.mjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-previous-release-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  const previous = path.join(root, 'beta.zip'), target = path.join(root, 'prepared.zip')
  const bytes = Buffer.from('published baseline'), digest = createHash('sha512').update(bytes).digest()
  const entry = { size: bytes.length, sha512: digest.toString('base64') }
  const fetch = () => fetchPublishedZip('https://invalid.example', target, root, entry, previous)
  fs.writeFileSync(previous, bytes)
  const directory = await fetch()
  assert.deepEqual(fs.readFileSync(target), bytes)
  assert.equal(fs.existsSync(directory), false)
  fs.unlinkSync(target)
  fs.writeFileSync(previous, Buffer.alloc(bytes.length))
  fs.mkdirSync(directory)
  fs.writeFileSync(path.join(directory, '0'), bytes)
  await fetch()
  // Simulate a passed drill and a failed publish. Retry offline in a new probe.
  fs.rmSync(directory, { recursive: true })
  fs.unlinkSync(target)
  await fetch()
  assert.deepEqual(fs.readFileSync(target), bytes)
})
