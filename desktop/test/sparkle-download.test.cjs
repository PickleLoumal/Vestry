const assert = require('node:assert/strict')
const { execFile, execFileSync } = require('node:child_process')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const https = require('node:https')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')
const { promisify } = require('node:util')

test('Sparkle resumes an interrupted HTTPS transfer and verifies its cached archive', async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sparkle-test-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  const script = path.join(root, 'scripts', 'fetch-sparkle.sh')
  const manifest = path.join(root, 'native', 'sparkle', 'release.json')
  fs.mkdirSync(path.dirname(script), { recursive: true })
  fs.mkdirSync(path.dirname(manifest), { recursive: true })
  fs.copyFileSync(path.join(__dirname, '../scripts/fetch-sparkle.sh'), script)
  fs.writeFileSync(path.join(root, 'LICENSE'), 'synthetic dependency')
  execFileSync('tar', ['-cJf', 'fixture.tar.xz', 'LICENSE'], { cwd: root })
  const bytes = fs.readFileSync(path.join(root, 'fixture.tar.xz'))
  const sha256 = createHash('sha256').update(bytes).digest('hex')
  const config = '[req]\ndistinguished_name=dn\nx509_extensions=cert\nprompt=no\n[dn]\nCN=localhost\n[cert]\nsubjectAltName=IP:127.0.0.1\nbasicConstraints=CA:TRUE\n'
  fs.writeFileSync(path.join(root, 'tls.conf'), config)
  execFileSync('openssl', ['req', '-x509', '-nodes', '-newkey', 'rsa:2048', '-days', '1',
    '-config', 'tls.conf', '-keyout', 'key.pem', '-out', 'cert.pem'], { cwd: root, stdio: 'ignore' })

  const ranges = []
  const split = Math.floor(bytes.length / 2)
  const server = https.createServer({
    cert: fs.readFileSync(path.join(root, 'cert.pem')),
    key: fs.readFileSync(path.join(root, 'key.pem')),
  }, (req, res) => {
    ranges.push(req.headers.range)
    if (ranges.length === 1) {
      res.writeHead(200, { 'Content-Length': bytes.length, 'Connection': 'close' })
      res.end(bytes.subarray(0, split))
    } else {
      res.writeHead(206, { 'Content-Range': `bytes ${split}-${bytes.length - 1}/${bytes.length}`,
        'Content-Length': bytes.length - split })
      res.end(bytes.subarray(split))
    }
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  t.after(() => new Promise(resolve => server.close(resolve)))
  fs.writeFileSync(manifest, JSON.stringify({ version: 'test', sha256, url: `https://127.0.0.1:${server.address().port}/sdk` }))
  const cache = path.join(root, 'external cache')
  const fetch = () => promisify(execFile)('bash', [script], { env: { ...process.env, NO_PROXY: '127.0.0.1',
    no_proxy: '127.0.0.1', CURL_CA_BUNDLE: path.join(root, 'cert.pem'), VESTRY_RUNTIME_CACHE_ROOT: cache } })
  const { stdout } = await fetch()
  assert.equal(fs.readFileSync(path.join(stdout.trim(), 'LICENSE'), 'utf8'), 'synthetic dependency')
  fs.rmSync(path.join(root, 'cache'), { recursive: true })
  await fetch()
  assert.deepEqual(ranges, [undefined, `bytes=${split}-`])
  const archive = path.join(cache, fs.readdirSync(cache)[0])
  fs.writeFileSync(archive, 'corrupt archive')
  await assert.rejects(fetch(), /checksum|FAILED/i)
  assert.equal(fs.existsSync(archive), false)
})
