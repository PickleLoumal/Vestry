const transientCodes = new Set([
  'ETIMEDOUT', 'ECONNRESET', 'ECONNREFUSED', 'EAI_AGAIN', 'ENETUNREACH', 'EHOSTUNREACH',
  'UND_ERR_CONNECT_TIMEOUT', 'UND_ERR_HEADERS_TIMEOUT', 'UND_ERR_BODY_TIMEOUT', 'UND_ERR_SOCKET',
  'ERR_CONNECTION_RESET', 'ERR_CONNECTION_CLOSED', 'ERR_CONNECTION_REFUSED', 'ERR_NETWORK_CHANGED',
  'ERR_TIMED_OUT', 'ERR_CONNECTION_TIMED_OUT', 'ERR_INTERNET_DISCONNECTED',
  'ERR_NAME_NOT_RESOLVED', 'ERR_ADDRESS_UNREACHABLE',
])

/** Classify the actual Node/TUF and Electron transport errors, not validation failures. */
export function isTransientUpdateError(error: unknown): boolean {
  for (let current = error, depth = 0; current instanceof Error && depth < 5; depth++) {
    const failure = current as Error & { code?: string; statusCode?: number; cause?: unknown }
    if (failure.statusCode !== undefined) return failure.statusCode >= 500 && failure.statusCode < 600
    if (['TimeoutError', 'AbortError'].includes(failure.name) ||
        (failure.code !== undefined && transientCodes.has(failure.code)) ||
        transientCodes.has(failure.message.replace(/^net::/, '')) ||
        // builder-util-runtime 9.7.0 emits these without a transport code.
        failure.message === 'Request timed out' ||
        failure.message === 'Request has been aborted by the server') return true
    current = failure.cause
  }
  return false
}
