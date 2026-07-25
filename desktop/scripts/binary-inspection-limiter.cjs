'use strict'

function requireConcurrency(rawValue) {
  const value = rawValue ?? '64'
  if (!/^[1-9]\d*$/.test(value)) {
    throw new Error(
      'VESTRY_BINARY_INSPECTION_CONCURRENCY must be an integer between 1 and 256'
    )
  }

  const concurrency = Number(value)
  if (!Number.isSafeInteger(concurrency) || concurrency > 256) {
    throw new Error(
      'VESTRY_BINARY_INSPECTION_CONCURRENCY must be an integer between 1 and 256'
    )
  }
  return concurrency
}

function createConcurrencyLimiter(maxConcurrency) {
  if (!Number.isSafeInteger(maxConcurrency) || maxConcurrency < 1) {
    throw new Error('maxConcurrency must be a positive integer')
  }

  let activeTasks = 0
  const waitingTasks = []

  async function acquire() {
    if (activeTasks >= maxConcurrency) {
      await new Promise((resolve) => waitingTasks.push(resolve))
    }
    activeTasks += 1
  }

  function release() {
    activeTasks -= 1
    waitingTasks.shift()?.()
  }

  return async function limit(task) {
    await acquire()
    try {
      return await task()
    } finally {
      release()
    }
  }
}

module.exports = {
  createConcurrencyLimiter,
  requireConcurrency,
}
