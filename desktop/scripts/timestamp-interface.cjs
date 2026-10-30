'use strict'

const { execFile } = require('node:child_process')
const http = require('node:http')
const os = require('node:os')

const APPLE_TIMESTAMP_URL = 'http://timestamp.apple.com/ts01'

function requestAppleTimestamp(body, networkInterface) {
  return new Promise((resolve, reject) => {
    const child = execFile('/usr/bin/curl', [
      '--disable', '--noproxy', '*', '--interface', `if!${networkInterface}`,
      '--connect-timeout', '10', '--max-time', '25', '--fail', '--silent',
      '--show-error', '-H', 'Content-Type: application/timestamp-query',
      '--data-binary', '@-', APPLE_TIMESTAMP_URL,
    ], { encoding: 'buffer', maxBuffer: 64 * 1024, timeout: 30_000 }, (error, stdout) => {
      if (error) reject(error)
      else resolve(stdout)
    })
    child.stdin.on('error', () => {}) // execFile reports the upstream failure.
    child.stdin.end(body)
  })
}

async function startTimestampRelay(networkInterface, request = requestAppleTimestamp) {
  const server = http.createServer(async (req, res) => {
    try {
      if (req.method !== 'POST' || req.url !== '/ts01') {
        res.writeHead(404).end()
        return
      }
      let length = 0
      const chunks = []
      for await (const chunk of req) {
        length += chunk.length
        if (length > 64 * 1024) {
          res.writeHead(413).end()
          return
        }
        chunks.push(chunk)
      }
      const reply = await request(Buffer.concat(chunks), networkInterface)
      res.writeHead(200, {
        'Content-Type': 'application/timestamp-reply',
        'Connection': 'close',
      }).end(reply)
    } catch {
      // codesign must fail rather than accept an absent or manufactured timestamp.
      console.warn('Apple timestamp request failed on the selected network interface')
      res.writeHead(502).end()
    }
  })
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', resolve)
  })
  return {
    url: `http://127.0.0.1:${server.address().port}/ts01`,
    close: async () => {
      server.closeAllConnections()
      await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()))
    },
  }
}

async function withTimestampInterface(configuration, action, {
  networkInterface = process.env.VESTRY_TIMESTAMP_NETWORK_INTERFACE,
  interfaces = os.networkInterfaces(),
  startRelay = startTimestampRelay,
} = {}) {
  if (!networkInterface) return action(configuration)
  if (!/^[a-zA-Z][a-zA-Z0-9_.-]{0,31}$/.test(networkInterface) ||
      !Object.hasOwn(interfaces, networkInterface)) {
    throw new Error('VESTRY_TIMESTAMP_NETWORK_INTERFACE must name an existing network interface')
  }
  const relay = await startRelay(networkInterface)
  console.log(`Apple timestamp network interface: ${networkInterface}`)
  try {
    return await action({
      ...configuration,
      optionsForFile: (filePath) => ({
        ...configuration.optionsForFile?.(filePath),
        timestamp: relay.url,
      }),
    })
  } finally {
    await relay.close()
  }
}

module.exports = { requestAppleTimestamp, startTimestampRelay, withTimestampInterface }
