const { spawn, execFileSync } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const path = require('node:path')

const desktop = path.resolve(__dirname, '..')
const executable = require('electron')

function launchArguments(environment, marker) {
  const args = ['-n', '-W', '-a', path.resolve(executable, '../../..')]
  // LaunchServices must own the app launch so TCC attributes Messages access to
  // Electron, not to the Terminal that runs tsup. Forward launch configuration
  // explicitly; never put the parent's credentials in open's command line.
  for (const key of [
    'PATH', 'VESTRY_DESKTOP_DEV', 'VESTRY_DESKTOP_API_PORT',
    'VESTRY_DESKTOP_RENDERER_URL', 'VESTRY_STARTUP_TRACE',
    'VESTRY_PYTHON', 'VESTRY_PG_BIN', 'VESTRY_DESKTOP_DETACH_SIDECAR',
  ]) {
    if (environment[key] !== undefined) args.push('--env', `${key}=${environment[key]}`)
  }
  return [...args, '--args', desktop, marker]
}

function launchedPids(processList, marker) {
  return processList.split('\n').flatMap(line => {
    const match = line.trim().match(/^(\d+)\s+(.+)$/)
    return match && match[2] === `${executable} ${desktop} ${marker}`
      ? [Number(match[1])] : []
  })
}

function main() {
  const marker = `--vestry-dev-launch=${randomUUID()}`
  const child = process.platform === 'darwin'
    ? spawn('/usr/bin/open', launchArguments(process.env, marker), { stdio: 'inherit' })
    : spawn(executable, [desktop], { stdio: 'inherit' })
  let stopping = false
  const stop = () => {
    if (stopping) return
    stopping = true
    // LaunchServices apps are not descendants of tsup. Preserve watch/quit
    // cleanup by stopping only the exact app instance started by this runner.
    if (process.platform === 'darwin') {
      const listing = execFileSync('/bin/ps', ['-axo', 'pid=,command='], { encoding: 'utf8' })
      for (const pid of launchedPids(listing, marker)) {
        try { process.kill(pid, 'SIGTERM') } catch (error) {
          if (error.code !== 'ESRCH') throw error
        }
      }
    }
    child.kill('SIGTERM')
  }
  process.on('SIGTERM', stop)
  process.on('SIGINT', stop)
  child.on('error', error => { console.error(error.message); process.exitCode = 1 })
  child.on('exit', code => { process.exitCode = stopping ? 0 : (code ?? 1) })
}

module.exports = { launchArguments, launchedPids }
if (require.main === module) main()
