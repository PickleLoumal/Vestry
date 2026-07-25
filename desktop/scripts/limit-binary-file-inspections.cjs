'use strict'

const path = require('node:path')
const {
  createConcurrencyLimiter,
  requireConcurrency,
} = require('./binary-inspection-limiter.cjs')

const appBuilderEntry = require.resolve('app-builder-lib')
const osxSignEntry = require.resolve('@electron/osx-sign', {
  paths: [path.dirname(appBuilderEntry)],
})
const binaryFileEntry = require.resolve('isbinaryfile', {
  paths: [path.dirname(osxSignEntry)],
})
const binaryFile = require(binaryFileEntry)
const concurrency = requireConcurrency(
  process.env.VESTRY_BINARY_INSPECTION_CONCURRENCY
)
const originalIsBinaryFile = binaryFile.isBinaryFile

if (typeof originalIsBinaryFile !== 'function') {
  throw new Error('isbinaryfile.isBinaryFile is unavailable')
}

const limit = createConcurrencyLimiter(concurrency)
binaryFile.isBinaryFile = (...args) =>
  limit(() => originalIsBinaryFile(...args))

console.log(`electron-builder binary inspection concurrency: ${concurrency}`)
