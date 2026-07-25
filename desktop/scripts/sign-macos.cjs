'use strict'

const fs = require('node:fs/promises')
const path = require('node:path')

const DEFAULT_INSPECTION_CONCURRENCY = 64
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

function isMachOMagic(buffer) {
  return buffer.length >= 4 && MACH_O_MAGICS.has(buffer.subarray(0, 4).toString('hex'))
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
      if (extension === '.app' || extension === '.framework') {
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
  const machOBinaries = []

  await mapWithConcurrency(files, concurrency, async (filePath) => {
    const handle = await fs.open(filePath, 'r')
    try {
      const magic = Buffer.allocUnsafe(4)
      const { bytesRead } = await handle.read(magic, 0, magic.length, 0)
      if (bytesRead === magic.length && isMachOMagic(magic)) {
        machOBinaries.push(filePath)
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

async function sign(configuration) {
  const osxSignEntry = require.resolve('@electron/osx-sign')
  const osxSign = require(osxSignEntry)
  const osxSignUtil = require(path.join(path.dirname(osxSignEntry), 'util.js'))
  const originalWalkAsync = osxSignUtil.walkAsync

  osxSignUtil.walkAsync = async (contentsPath) => {
    const result = await discoverSignTargets(contentsPath)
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

  try {
    await osxSign.signAsync(configuration)
  } finally {
    osxSignUtil.walkAsync = originalWalkAsync
  }
}

module.exports = {
  collectBundleContents,
  discoverSignTargets,
  isMachOMagic,
  mapWithConcurrency,
  requireInspectionConcurrency,
  sign,
}
