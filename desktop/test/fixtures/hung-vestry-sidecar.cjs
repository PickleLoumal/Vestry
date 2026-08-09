const net = require('node:net')

const portFlag = process.argv.indexOf('--port')
const port = Number(process.argv[portFlag + 1])
if (!Number.isInteger(port) || port <= 0) {
  throw new Error('A valid --port is required')
}

const server = net.createServer(() => {
  // Deliberately accept TCP connections without answering HTTP. This models a
  // detached Uvicorn sidecar stuck during shutdown or hot reload.
})
server.listen(port, '127.0.0.1', () => process.stdout.write('LISTENING\n'))
