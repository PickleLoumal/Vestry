// These stores feed Sentry's OfflineStore.shift: an empty result ends the SDK's drain.
export function queueReadRetry() {
  let timer: ReturnType<typeof setTimeout> | undefined
  let delay = 5_000
  return {
    schedule(wake: () => void) {
      if (timer !== undefined) return
      timer = setTimeout(() => {
        timer = undefined
        wake()
      }, delay)
      if (typeof timer === 'object') timer.unref()
      delay = Math.min(delay * 2, 3_600_000)
    },
    reset() {
      clearTimeout(timer)
      timer = undefined
      delay = 5_000
    },
  }
}
