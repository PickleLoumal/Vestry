const assert = require('node:assert/strict')
const test = require('node:test')
const http = require('node:http')
const { waitForHealth } = require('./source-module.cjs')('health')
async function fixture(handler, run) {
  const server = http.createServer(handler)
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try { await run(`http://127.0.0.1:${server.address().port}/ready`) }
  finally { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)) }
}
test('stalled headers cannot outlive the readiness budget', {timeout: 3000}, async () => {
  await fixture(() => {}, async url => {
    const started = performance.now()
    await assert.rejects(waitForHealth(url, 100), /Backend health check timed out/)
    assert.ok(performance.now() - started < 1000)
  })
})
test('non-ready responses retry until a successful status', async () => {
  let attempts = 0
  await fixture((_req, res) => {res.statusCode = ++attempts < 2 ? 503 : 200; res.end()}, async url => {
    await waitForHealth(url, 1500)
    assert.equal(attempts, 2)
  })
})
test('a successful status does not wait for a never-ending response body', {timeout:3000}, async () => {
  await fixture((_req,res) => {res.writeHead(200); res.flushHeaders()}, async url => {
    await waitForHealth(url, 1000)
  })
})
test('zero budget makes no request and exhausted failures keep the existing error', async () => {
  let attempts=0
  await fixture((_req,res) => {attempts++;res.writeHead(503);res.end()}, async url => {
    await assert.rejects(waitForHealth(url,0), /Backend health check timed out/)
    assert.equal(attempts,0)
    await assert.rejects(waitForHealth(url,80), /Backend health check timed out/)
    // A fractional timer remainder may permit a final request before the deadline.
    assert.ok(attempts >= 1)
  })
})
