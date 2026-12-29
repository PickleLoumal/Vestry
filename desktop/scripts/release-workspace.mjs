import { execFileSync } from 'node:child_process'
import {
  appendFileSync, chmodSync, existsSync, lstatSync, mkdirSync, readdirSync,
  readFileSync, realpathSync, rmSync, rmdirSync, writeFileSync,
} from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { cleanupNotarizationState } from './notarize-macos.mjs'

const remove = dir => rmSync(dir, { recursive: true, force: true, maxRetries: 3 })

// Only touch scratch space claimed by this repository. Reports and logs stay
// in place on failure. A hard stop leaves the marker for the next serial run.
function pruneProbe(probe, owner) {
  const marker = path.join(probe, owner)
  if (!lstatSync(probe, { throwIfNoEntry: false })?.isDirectory() ||
      !lstatSync(marker, { throwIfNoEntry: false })?.isFile()) return
  const processes = execFileSync('ps', ['-axo', 'args='], { encoding: 'utf8' })
  if (processes.includes(probe + '/')) throw new Error('Release probe is still in use: ' + probe)
  const image = path.join(probe, 'sparkle-installation.sparseimage')
  if (existsSync(image) && process.platform === 'darwin' &&
      execFileSync('hdiutil', ['info'], { encoding: 'utf8' }).includes(image)) {
    throw new Error('Upgrade disk image is still mounted: ' + image)
  }
  remove(image)
  remove(path.join(probe, 'Applications'))
  const upgrade = path.join(probe, 'u')
  if (lstatSync(upgrade, { throwIfNoEntry: false })?.isDirectory()) {
    const receipt = path.join(upgrade, 'upgrade-installation.json')
    if (lstatSync(receipt, { throwIfNoEntry: false })?.isFile()) {
      const install = JSON.parse(readFileSync(receipt, 'utf8'))
      const dir = install.applications
      if (install.internalInstall && !install.cleaned && existsSync(dir)) {
        if (path.dirname(dir) !== path.join(os.homedir(), 'Applications') ||
            !/^\.vestry-upgrade-[a-zA-Z0-9]+$/.test(path.basename(dir)) ||
            !lstatSync(dir).isDirectory() || processes.includes(dir + '/') ||
            readFileSync(path.join(dir, '.vestry-probe'), 'utf8') !== upgrade) {
          throw new Error('Cannot confirm an idle, owned internal test installation')
        }
        remove(dir)
        writeFileSync(receipt, JSON.stringify({ ...install, cleaned: true }))
      }
    }
    for (const name of readdirSync(upgrade)) {
      if (name === 'Applications' || name === 'artifacts' || /^sparkle-[a-zA-Z0-9]{6}$/.test(name)) {
        remove(path.join(upgrade, name))
      }
    }
    const home = path.join(upgrade, 'home')
    if (lstatSync(home, { throwIfNoEntry: false })?.isDirectory()) {
      for (const name of readdirSync(home)) {
        if (name !== 'logs') remove(path.join(home, name))
      }
    }
  }
  rmSync(marker)
  if (!readdirSync(probe).length) rmdirSync(probe)
  console.log('Reclaimed release probe: ' + probe)
}

// Both workflows use the publishing attempt for probes and the signed source
// for recovery. A recovery workflow's own SHA and run ID can differ from both.
export async function manageWorkspace(mode, root, env) {
  const { GITHUB_REPOSITORY: repo, RELEASE_SOURCE_SHA: source, RELEASE_CHANNEL: channel,
    RELEASE_RUN_ID: run, RELEASE_RUN_ATTEMPT: attempt } = env
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo) || !/^[a-f0-9]{40}$/.test(source) ||
      !['beta', 'stable'].includes(channel) || !/^[1-9]\d*$/.test(run) || !/^[1-9]\d*$/.test(attempt)) {
    throw new Error('Invalid release workspace identity')
  }

  function directory(...parts) {
    let dir = root
    for (const part of parts) {
      dir = path.join(dir, part)
      if (lstatSync(dir, { throwIfNoEntry: false })?.isSymbolicLink()) {
        throw new Error('Refusing symlink in release workspace: ' + dir)
      }
    }
    return dir
  }

  const repository = repo.replace('/', '-')
  const owner = '.pending-' + repository
  const state = directory('state', repository, source, channel)
  const probes = directory('probes', run + '-' + attempt)
  const recovery = {
    VESTRY_NOTARIZATION_STATE: path.join(state, 'notarization.json'),
    VESTRY_NOTARIZATION_ARCHIVE: path.join(state, 'Vestry.app.zip'),
    VESTRY_NOTARIZATION_LOG: path.join(state, 'notarization-log.json'),
    VESTRY_NOTARIZATION_SOURCE_SHA: source,
    VESTRY_NOTARIZATION_CHANNEL: channel,
  }
  if (mode === 'prune') return pruneProbe(probes, owner)
  if (mode === 'cleanup') {
    // A manual finalizer may be the first step after a hard stop.
    pruneProbe(probes, owner)
    await cleanupNotarizationState({
      appPath: 'desktop/release/mac-arm64/Vestry.app',
      environment: recovery,
    })
    remove(probes)
    return
  }
  if (mode !== 'prepare') throw new Error('Expected prepare, prune or cleanup')
  const cache = directory('cache', 'runtime')
  chmodSync(root, 0o700)
  const parent = path.dirname(probes)
  for (const dir of [state, cache, parent]) {
    mkdirSync(dir, { recursive: true, mode: 0o700 })
    chmodSync(dir, 0o700)
  }
  for (const name of readdirSync(parent)) {
    if (!/^[1-9]\d*-[1-9]\d*$/.test(name)) continue
    try {
      pruneProbe(path.join(parent, name), owner)
    } catch (error) {
      console.warn('Preserved interrupted probe ' + name + ': ' + error.message)
    }
  }
  mkdirSync(probes, { mode: 0o700 })
  writeFileSync(path.join(probes, owner), '')
  const values = { ...recovery, VESTRY_RUNTIME_CACHE_ROOT: cache, VESTRY_RELEASE_PROBE_ROOT: probes }
  appendFileSync(env.GITHUB_ENV, Object.entries(values).map(([key, value]) => key + '=' + value + '\n').join(''))
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const root = realpathSync(process.env.VESTRY_RELEASE_ROOT)
  if (!root.startsWith('/Volumes/') || /[\r\n]/.test(root)) {
    throw new Error('VESTRY_RELEASE_ROOT must be on an external /Volumes path')
  }
  await manageWorkspace(process.argv[2], root, process.env)
}
