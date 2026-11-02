'use strict'

const fs = require('node:fs/promises')
const path = require('node:path')
const { execFile } = require('node:child_process')
const { promisify } = require('node:util')
const { withTimestampInterface } = require('./timestamp-interface.cjs')

const execFileAsync = promisify(execFile)

const DEFAULT_INSPECTION_CONCURRENCY = 64
const DEFAULT_SIGNING_CONCURRENCY = 4
const DEFAULT_TIMESTAMP_RETRY_DELAYS_MS = Object.freeze([1_000, 3_000, 7_000])
const MACH_O_MAGICS = new Set([
  'cafebabe', // universal (big endian)
  'bebafeca', // universal (little endian)
  'cafebabf', // universal 64-bit (big endian)
  'bfbafeca', // universal 64-bit (little endian)
  'feedface', // Mach-O 32-bit (big endian)
  'cefaedfe', // Mach-O 32-bit (little endian)
  'feedfacf', // Mach-O 64-bit (big endian)
  'cffaedfe', // Mach-O 64-bit (little endian)
])

function requireInspectionConcurrency(rawValue) {
  const value = rawValue ?? String(DEFAULT_INSPECTION_CONCURRENCY)
  if (!/^[1-9]\d*$/.test(value)) {
    throw new Error(
      'VESTRY_MACHO_INSPECTION_CONCURRENCY must be an integer between 1 and 256'
    )
  }

  const concurrency = Number(value)
  if (!Number.isSafeInteger(concurrency) || concurrency > 256) {
    throw new Error(
      'VESTRY_MACHO_INSPECTION_CONCURRENCY must be an integer between 1 and 256'
    )
  }
  return concurrency
}

function requireSigningConcurrency(rawValue) {
  const value = rawValue ?? String(DEFAULT_SIGNING_CONCURRENCY)
  if (!/^[1-9]\d*$/.test(value)) {
    throw new Error(
      'VESTRY_CODESIGN_CONCURRENCY must be an integer between 1 and 8'
    )
  }

  const concurrency = Number(value)
  if (!Number.isSafeInteger(concurrency) || concurrency > 8) {
    throw new Error(
      'VESTRY_CODESIGN_CONCURRENCY must be an integer between 1 and 8'
    )
  }
  return concurrency
}

function isMachOMagic(buffer) {
  return buffer.length >= 4 && MACH_O_MAGICS.has(buffer.subarray(0, 4).toString('hex'))
}

function isTimestampServiceUnavailable(error) {
  const detail = [error?.message, error?.stderr, error?.stdout]
    .filter((value) => typeof value === 'string')
    .join('\n')
  return /timestamp service is not available|a timestamp was expected but was not found/i.test(detail)
}

async function mapWithConcurrency(items, concurrency, task) {
  let cursor = 0
  const workers = Array.from(
    { length: Math.min(concurrency, items.length) },
    async () => {
      while (cursor < items.length) {
        const index = cursor
        cursor += 1
        await task(items[index], index)
      }
    }
  )
  await Promise.all(workers)
}

async function collectBundleContents(root) {
  const files = []
  const bundles = []
  const directories = [root]

  while (directories.length > 0) {
    const directory = directories.pop()
    const entries = await fs.readdir(directory, { withFileTypes: true })

    for (const entry of entries) {
      const filePath = path.join(directory, entry.name)
      if (entry.isSymbolicLink()) {
        continue
      }
      if (entry.isFile()) {
        if (!entry.name.endsWith('.cstemp')) {
          files.push(filePath)
        }
        continue
      }
      if (!entry.isDirectory()) {
        continue
      }

      directories.push(filePath)
      const extension = path.extname(entry.name)
      if (extension === '.app' || extension === '.framework' || extension === '.xpc') {
        bundles.push(filePath)
      }
    }
  }

  return { files, bundles }
}

async function discoverSignTargets(
  root,
  {
    concurrency = requireInspectionConcurrency(
      process.env.VESTRY_MACHO_INSPECTION_CONCURRENCY
    ),
  } = {}
) {
  const startedAt = Date.now()
  const { files, bundles } = await collectBundleContents(root)
  // codesign treats a bundle's main executable as the entire bundle, even
  // when passed a file path. Sign it only via the enclosing bundle, after
  // its helpers; queuing it as a parallel leaf races their .cstemp writes.
  const enclosingApp = path.basename(root) === 'Contents' &&
    path.extname(path.dirname(root)) === '.app' ? [path.dirname(root)] : []
  const bundleExecutables = new Set()
  for (const bundle of [...bundles, ...enclosingApp]) {
    const framework = path.extname(bundle) === '.framework'
    const info = path.join(bundle, framework ? 'Resources' : 'Contents', 'Info.plist')
    try {
      await fs.access(info)
    } catch (error) {
      if (error.code === 'ENOENT') continue
      throw error
    }
    const { stdout } = await execFileAsync('/usr/bin/plutil', [
      '-extract', 'CFBundleExecutable', 'raw', '-o', '-', info,
    ])
    const executable = path.join(bundle, framework ? '' : 'Contents/MacOS', stdout.trim())
    bundleExecutables.add(await fs.realpath(executable))
  }
  const machOBinaries = []

  await mapWithConcurrency(files, concurrency, async (filePath) => {
    const handle = await fs.open(filePath, 'r')
    try {
      const magic = Buffer.allocUnsafe(4)
      const { bytesRead } = await handle.read(magic, 0, magic.length, 0)
      if (bytesRead === magic.length && isMachOMagic(magic)) {
        if (!bundleExecutables.has(await fs.realpath(filePath))) {
          machOBinaries.push(filePath)
        }
      }
    } finally {
      await handle.close()
    }
  })

  return {
    targets: [...machOBinaries, ...bundles],
    fileCount: files.length,
    machOCount: machOBinaries.length,
    bundleCount: bundles.length,
    durationMs: Date.now() - startedAt,
  }
}

function createConcurrentCodesignExecutor(
  execute,
  {
    concurrency = requireSigningConcurrency(process.env.VESTRY_CODESIGN_CONCURRENCY),
    sleep = (duration) => new Promise((resolve) => setTimeout(resolve, duration)),
    timestampRetryDelaysMs = DEFAULT_TIMESTAMP_RETRY_DELAYS_MS,
  } = {}
) {
  let pendingLeaves = []

  async function executeWithTimestampRetry(file, args, options) {
    const usesTimestampService =
      file === 'codesign' &&
      Array.isArray(args) &&
      args.includes('--sign') &&
      (args.includes('--timestamp') || args.some((arg) =>
        arg.startsWith('--timestamp=') && arg !== '--timestamp=none'))
    let attempt = 0

    while (true) {
      try {
        return await execute(file, args, options)
      } catch (error) {
        const retryDelay = timestampRetryDelaysMs[attempt]
        if (
          !usesTimestampService ||
          !isTimestampServiceUnavailable(error) ||
          retryDelay === undefined
        ) {
          throw error
        }
        attempt += 1
        console.warn(
          [
            'macOS timestamp retry:',
            `attempt=${attempt + 1}/${timestampRetryDelaysMs.length + 1}`,
            `delay=${retryDelay}ms`,
          ].join(' ')
        )
        await sleep(retryDelay)
      }
    }
  }

  async function flushLeaves() {
    if (pendingLeaves.length === 0) return
    const batch = pendingLeaves
    pendingLeaves = []
    const startedAt = Date.now()
    let firstError = null
    await mapWithConcurrency(batch, concurrency, async ({ file, args, options }) => {
      if (firstError) return
      try {
        await executeWithTimestampRetry(file, args, options)
      } catch (error) {
        firstError ??= error
      }
    })
    if (firstError) throw firstError
    console.log(
      [
        'macOS leaf signing batch:',
        `targets=${batch.length}`,
        `concurrency=${concurrency}`,
        `duration=${((Date.now() - startedAt) / 1000).toFixed(1)}s`,
      ].join(' ')
    )
  }

  return async (file, args, options = {}) => {
    const isSigningCommand =
      file === 'codesign' &&
      Array.isArray(args) &&
      args.includes('--sign') &&
      !args.includes('--verify')
    if (isSigningCommand) {
      const target = args.at(-1)
      if (typeof target === 'string') {
        const stat = await fs.stat(target)
        if (stat.isFile()) {
          pendingLeaves.push({ file, args, options })
          return ''
        }
      }
    }

    // A directory target is a framework/helper/app bundle. Its resource seal
    // depends on every enclosed leaf signature, so finish the parallel leaf
    // layer before preserving osx-sign's original inside-out bundle order.
    await flushLeaves()
    return executeWithTimestampRetry(file, args, options)
  }
}

async function sign(configuration) {
  const osxSignEntry = require.resolve('@electron/osx-sign')
  const osxSign = require(osxSignEntry)
  const osxSignUtil = require(path.join(path.dirname(osxSignEntry), 'util.js'))
  const originalWalkAsync = osxSignUtil.walkAsync
  const originalExecFileAsync = osxSignUtil.execFileAsync
  const signingStartedAt = Date.now()
  let scanCompletedAt = null

  osxSignUtil.walkAsync = async (contentsPath) => {
    const result = await discoverSignTargets(contentsPath)
    scanCompletedAt = Date.now()
    console.log(
      [
        'macOS sign scan:',
        `files=${result.fileCount}`,
        `mach-o=${result.machOCount}`,
        `bundles=${result.bundleCount}`,
        `duration=${(result.durationMs / 1000).toFixed(1)}s`,
      ].join(' ')
    )
    return result.targets
  }
  osxSignUtil.execFileAsync = createConcurrentCodesignExecutor(
    originalExecFileAsync
  )

  try {
    await withTimestampInterface(configuration, (options) => osxSign.signAsync(options))
    const completedAt = Date.now()
    console.log(
      [
        'macOS signing complete:',
        `codesign=${((completedAt - (scanCompletedAt ?? signingStartedAt)) / 1000).toFixed(1)}s`,
        `total=${((completedAt - signingStartedAt) / 1000).toFixed(1)}s`,
      ].join(' ')
    )
  } finally {
    osxSignUtil.walkAsync = originalWalkAsync
    osxSignUtil.execFileAsync = originalExecFileAsync
  }
}

module.exports = {
  collectBundleContents,
  createConcurrentCodesignExecutor,
  discoverSignTargets,
  isMachOMagic,
  isTimestampServiceUnavailable,
  mapWithConcurrency,
  requireInspectionConcurrency,
  requireSigningConcurrency,
  sign,
}
