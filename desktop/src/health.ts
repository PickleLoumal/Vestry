/** Wait for HTTP readiness without allowing one stalled request to exceed the budget. */
export async function waitForHealth(healthUrl: string, timeoutMs = 60_000): Promise<void> {
  const deadline = performance.now() + timeoutMs
  while (performance.now() < deadline) {
    const remainingMs = Math.max(1, Math.ceil(deadline - performance.now()))
    try {
      const response = await fetch(healthUrl, {
        signal: AbortSignal.timeout(remainingMs),
      })
      // Readiness is determined by the status, not the response body. Release it
      // without waiting for a slow or streaming body to finish.
      void response.body?.cancel().catch(() => {})
      if (response.ok && performance.now() < deadline) return
    } catch {
      // Backend still binding or the request exhausted its budget.
    }
    const delayMs = Math.min(300, deadline - performance.now())
    if (delayMs > 0) await new Promise(resolve => setTimeout(resolve, delayMs))
  }
  throw new Error('Backend health check timed out')
}
