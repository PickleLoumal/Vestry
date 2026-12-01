// These stores feed Sentry's OfflineStore.shift: an empty result ends the SDK's drain.
export function queueReadRetry(
  startTimer: (wake: () => void, delay: number) => ReturnType<typeof setTimeout> = setTimeout
) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let delay = 5_000
  return {
    schedule(wake: () => void) {
      if (timer !== undefined) return
      timer = startTimer(() => {
        timer = undefined
        wake()
      }, delay)
      delay = Math.min(delay * 2, 3_600_000)
    },
    reset() {
      clearTimeout(timer)
      timer = undefined
      delay = 5_000
    },
  }
}
