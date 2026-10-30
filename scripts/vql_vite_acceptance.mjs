import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const frontend = path.join(root, 'frontend')
const dependencies = realpathSync(path.join(frontend, 'node_modules'))
const { createServer } = await import(path.join(dependencies, 'vite/dist/node/index.js'))
const server = await createServer({
  root: frontend,
  configFile: path.join(frontend, 'vite.config.ts'),
  cacheDir: '/tmp/vestry-vql-acceptance/node_modules/.vite',
  server: {
    host: '127.0.0.1', port: 5176, strictPort: true,
    fs: { allow: [root, dependencies, '/tmp/vestry-vql-acceptance',
      realpathSync(path.join(root, 'packages/runtime-contracts/node_modules'))] },
  },
})
await server.listen()
