const path = require('node:path')
const { spawn } = require('node:child_process')

function requiredEnvironment(name) {
  const value = process.env[name]
  if (!value) throw new Error(`${name} is required`)
  return value
}

const python = requiredEnvironment('VESTRY_TEST_PYTHON')
const backendRoot = requiredEnvironment('VESTRY_TEST_BACKEND_ROOT')
const workspaceRoot = requiredEnvironment('VESTRY_TEST_WORKSPACE_ROOT')
const manifest = requiredEnvironment('VESTRY_TEST_MANIFEST')
const fixture = path.join(__dirname, 'production-parent-pipe-runtime.py')

const backend = spawn(
  python,
  [
    '-I',
    fixture,
    '--backend-root',
    backendRoot,
    '--workspace-root',
    workspaceRoot,
    '--manifest',
    manifest,
  ],
  {
    cwd: backendRoot,
    env: process.env,
    stdio: ['pipe', 'pipe', 'pipe'],
    detached: true,
  }
)

backend.stdout.on('data', (chunk) => process.stdout.write(chunk))
backend.stderr.on('data', (chunk) => process.stderr.write(chunk))
backend.once('error', (error) => {
  process.stderr.write(`${error.stack ?? String(error)}\n`)
  process.exitCode = 1
})
backend.once('exit', (code, signal) => {
  if (code !== 0) {
    process.stderr.write(
      `production parent-pipe runtime exited code=${code} signal=${signal}\n`
    )
    process.exitCode = 1
  }
})
