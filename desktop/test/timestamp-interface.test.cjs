const assert = require('node:assert/strict')
const test = require('node:test')
const { startTimestampRelay, withTimestampInterface } = require('../scripts/timestamp-interface.cjs')

test('default signing preserves configuration and does not start a relay', async () => {
  const config = { identity: 'existing identity' }
  const result = await withTimestampInterface(config, async (actual) => {
    assert.equal(actual, config)
    return 'signed'
  }, { networkInterface: '', startRelay: () => assert.fail('unexpected relay') })
  assert.equal(result, 'signed')
})

test('selected interface preserves binary timestamp requests and replies', async () => {
  const query = Buffer.from([0x30, 0, 0xff, 0x80, 0x0a])
  const reply = Buffer.from([0x30, 0xff, 0, 0x80])
  const relay = await startTimestampRelay('en1', async (body, iface) => {
    assert.deepEqual(body, query)
    assert.equal(iface, 'en1')
    return reply
  })
  try {
    const response = await fetch(relay.url, { method: 'POST', body: query })
    assert.equal(response.status, 200)
    assert.equal(response.headers.get('content-type'), 'application/timestamp-reply')
    assert.deepEqual(Buffer.from(await response.arrayBuffer()), reply)
  } finally {
    await relay.close()
  }
  await assert.rejects(fetch(relay.url))
})

test('upstream errors fail the timestamp request without a successful reply', async () => {
  const relay = await startTimestampRelay('en1', async () => { throw new Error('upstream timeout') })
  try {
    const response = await fetch(relay.url, { method: 'POST', body: 'query' })
    assert.equal(response.status, 502)
    assert.equal(await response.text(), '')
  } finally {
    await relay.close()
  }
})

test('relay rejects unsupported and oversized requests before contacting Apple', async () => {
  const relay = await startTimestampRelay('en1', async () => assert.fail('unexpected upstream request'))
  try {
    assert.equal((await fetch(relay.url)).status, 404)
    assert.equal((await fetch(`${relay.url}/other`, { method: 'POST' })).status, 404)
    assert.equal((await fetch(relay.url, { method: 'POST', body: Buffer.alloc(65537) })).status, 413)
  } finally {
    await relay.close()
  }
})

for (const fails of [false, true]) {
  test(`signing ${fails ? 'failure' : 'success'} closes the selected-interface relay`, async () => {
    let closed = false
    const config = { identity: 'identity', hardenedRuntime: true }
    const promise = withTimestampInterface(config, async (actual) => {
      assert.deepEqual(actual, { ...config, timestamp: 'http://127.0.0.1:1234/ts01' })
      if (fails) throw new Error('signature failed')
      return 'signed'
    }, {
      networkInterface: 'en1', interfaces: { en1: [] },
      startRelay: async (iface) => {
        assert.equal(iface, 'en1')
        return { url: 'http://127.0.0.1:1234/ts01', close: async () => { closed = true } }
      },
    })
    if (fails) await assert.rejects(promise, /signature failed/)
    else assert.equal(await promise, 'signed')
    assert.equal(closed, true)
    assert.equal(config.timestamp, undefined)
  })
}

test('an invalid or absent interface cannot silently fall back to system routing', async () => {
  for (const networkInterface of ['missing', '--proxy', 'en1\nextra']) {
    await assert.rejects(withTimestampInterface({}, () => assert.fail('unexpected signing'), {
      networkInterface, interfaces: { en1: [] }, startRelay: () => assert.fail('unexpected relay'),
    }), /must name an existing network interface/)
  }
})
