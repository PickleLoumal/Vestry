import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SEMVER =
  /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/

function requireSemver(version) {
  if (!SEMVER.test(version)) {
    throw new Error(`Release version must be valid SemVer without a v prefix: ${version}`)
  }
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}

function writeJson(file, value) {
  fs.writeFileSync(file, `${JSON.stringify(value, null, 2)}\n`)
}

function pyprojectVersion(text) {
  const match = text.match(
    /^\[project\]\s*$[\s\S]*?^version\s*=\s*"([^"]+)"\s*$/m
  )
  if (!match) throw new Error('pyproject.toml is missing [project].version')
  return match[1]
}

function uvLockVersion(text) {
  const match = text.match(
    /^\[\[package\]\]\s*$\n^name = "vestry"\s*$\n^version = "([^"]+)"\s*$/m
  )
  if (!match) throw new Error('uv.lock is missing the vestry package version')
  return match[1]
}

function pythonModuleVersion(text) {
  const match = text.match(/^__version__\s*=\s*"([^"]+)"\s*$/m)
  if (!match) throw new Error('vestry/_version.py is missing __version__')
  return match[1]
}

export function checkReleaseVersion(version, repositoryRoot) {
  requireSemver(version)
  const desktopDirectory = path.join(repositoryRoot, 'desktop')
  const packageJson = readJson(path.join(desktopDirectory, 'package.json'))
  const packageLock = readJson(path.join(desktopDirectory, 'package-lock.json'))
  const rootVersion = fs.readFileSync(path.join(repositoryRoot, 'VERSION'), 'utf8').trim()
  const pythonVersion = pyprojectVersion(
    fs.readFileSync(path.join(repositoryRoot, 'pyproject.toml'), 'utf8')
  )
  const uvVersion = uvLockVersion(
    fs.readFileSync(path.join(repositoryRoot, 'uv.lock'), 'utf8')
  )
  const pythonModule = pythonModuleVersion(
    fs.readFileSync(path.join(repositoryRoot, 'vestry', '_version.py'), 'utf8')
  )
  const versions = {
    VERSION: rootVersion,
    'desktop/package.json': packageJson.version,
    'desktop/package-lock.json': packageLock.version,
    'desktop/package-lock.json#root': packageLock.packages?.['']?.version,
    'pyproject.toml': pythonVersion,
    'uv.lock': uvVersion,
    'vestry/_version.py': pythonModule,
  }
  const mismatches = Object.entries(versions).filter(([, actual]) => actual !== version)
  if (mismatches.length) {
    throw new Error(
      `Release version ${version} does not match: ${mismatches
        .map(([source, actual]) => `${source}=${actual ?? '<missing>'}`)
        .join(', ')}`
    )
  }
  return versions
}

export function syncReleaseVersion(version, repositoryRoot) {
  requireSemver(version)
  const desktopDirectory = path.join(repositoryRoot, 'desktop')
  const packageFile = path.join(desktopDirectory, 'package.json')
  const lockFile = path.join(desktopDirectory, 'package-lock.json')
  const pyprojectFile = path.join(repositoryRoot, 'pyproject.toml')
  const uvLockFile = path.join(repositoryRoot, 'uv.lock')
  const pythonVersionFile = path.join(repositoryRoot, 'vestry', '_version.py')
  const packageJson = readJson(packageFile)
  const packageLock = readJson(lockFile)
  const pyproject = fs.readFileSync(pyprojectFile, 'utf8')
  const uvLock = fs.readFileSync(uvLockFile, 'utf8')
  const pythonModule = fs.readFileSync(pythonVersionFile, 'utf8')

  if (!packageLock.packages?.['']) {
    throw new Error('Desktop package-lock.json is missing its root package')
  }
  packageJson.version = version
  packageLock.version = version
  packageLock.packages[''].version = version

  fs.writeFileSync(path.join(repositoryRoot, 'VERSION'), `${version}\n`)
  writeJson(packageFile, packageJson)
  writeJson(lockFile, packageLock)
  fs.writeFileSync(
    pyprojectFile,
    pyproject.replace(
      /^(\[project\]\s*$[\s\S]*?^version\s*=\s*")[^"]+(".*$)/m,
      `$1${version}$2`
    )
  )
  fs.writeFileSync(
    uvLockFile,
    uvLock.replace(
      /^(\[\[package\]\]\s*$\n^name = "vestry"\s*$\n^version = ")[^"]+(".*$)/m,
      `$1${version}$2`
    )
  )
  fs.writeFileSync(
    pythonVersionFile,
    pythonModule.replace(
      /^(__version__\s*=\s*")[^"]+(".*$)/m,
      `$1${version}$2`
    )
  )
  return checkReleaseVersion(version, repositoryRoot)
}

const isCli = process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])
if (isCli) {
  const checkOnly = process.argv[2] === '--check'
  const version = process.argv[checkOnly ? 3 : 2] ?? ''
  const repositoryRoot = path.resolve(
    process.argv[checkOnly ? 4 : 3] ??
      path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
  )
  const result = checkOnly
    ? checkReleaseVersion(version, repositoryRoot)
    : syncReleaseVersion(version, repositoryRoot)
  process.stdout.write(`${JSON.stringify(result)}\n`)
}
