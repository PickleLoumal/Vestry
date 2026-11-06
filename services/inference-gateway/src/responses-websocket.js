// Responses WebSocket continuation belongs to this authenticated connection.
// The shared provider key never authorizes an arbitrary response ID from a client.
const MAX_FRAME_BYTES = 8 * 1024 * 1024

export async function bridgeResponsesWebSocket({
  request, url, headers, route, userId, env, upstreamFetch,
  webSocketPair, upgradeResponse, prepareInferenceBody,
}) {
  let upstream
  try {
    upstream = await upstreamFetch(url.toString(), {
      method: 'GET', headers: {
        ...headers, upgrade: 'websocket',
        'OpenAI-Beta': 'responses_websockets=2026-02-06',
      },
      redirect: 'manual', signal: request.signal,
    })
  } catch {
    return Response.json({ error: { code: 'model_connection_failed' } }, { status: 502 })
  }
  // Unsupported upgrades are handled by the client's existing HTTP transport.
  if (upstream.status !== 101 || !upstream.webSocket) {
    const status = upstream.status >= 400 ? upstream.status : 502
    const retryHeaders = new Headers()
    const retryAfter = upstream.headers.get('retry-after')
    if (retryAfter) retryHeaders.set('retry-after', retryAfter)
    await upstream.body?.cancel()
    return Response.json({ error: { code: 'websocket_upgrade_unavailable' } }, { status, headers: retryHeaders })
  }

  const [client, server] = Object.values(webSocketPair())
  const remote = upstream.webSocket
  let closed = false
  let inFlight = false
  let lastResponseId = null
  const finish = (code = 1000, reason = '') => {
    if (closed) return
    closed = true
    server.close(code, reason)
    remote.close(code, reason)
  }
  const reject = (code, status = 400) => {
    if (!closed) server.send(JSON.stringify({
      type: 'error', status,
      ...(status === 429 ? { retry_after: 60 } : {}),
      error: { type: 'vestry_gateway', code, message: code },
    }))
  }

  server.addEventListener('message', async ({ data }) => {
    if (closed) return
    if (typeof data !== 'string') return reject('invalid_request_body')
    if (new TextEncoder().encode(data).byteLength > MAX_FRAME_BYTES) {
      return reject('request_too_large', 413)
    }
    let body
    try { body = JSON.parse(data) } catch { return reject('invalid_request_body') }
    if (body?.type !== 'response.create') return reject('operation_not_enabled', 403)
    if (inFlight) return reject('response_in_progress', 409)
    const invalid = prepareInferenceBody(body, {
      route, provider: 'openai', operation: 'responses', userId,
      allowPreviousResponse: true,
    })
    if (invalid) {
      const detail = await invalid.json()
      return reject(detail.error.code, invalid.status)
    }
    if (body.previous_response_id && body.previous_response_id !== lastResponseId) {
      return reject('previous_response_not_found')
    }
    inFlight = true
    try {
      const { success } = await env.USER_RATE_LIMIT.limit({ key: userId })
      if (!success) {
        inFlight = false
        return reject('request_limit_reached', 429)
      }
      if (!closed) remote.send(JSON.stringify(body))
    } catch {
      inFlight = false
      reject('service_unavailable', 503)
      finish(1011, 'service_unavailable')
    }
  })
  remote.addEventListener('message', ({ data }) => {
    if (closed) return
    let event
    try { event = JSON.parse(data) } catch {
      reject('invalid_upstream_event', 502)
      return finish(1011, 'invalid_upstream_event')
    }
    if (event.type === 'response.completed') {
      lastResponseId = event.response.id
      inFlight = false
    } else if (['response.failed', 'response.incomplete', 'error'].includes(event.type)) {
      inFlight = false
    }
    // Preserve terminal usage exactly: the local accounting owner records it.
    server.send(data)
  })
  for (const socket of [server, remote]) {
    socket.addEventListener('close', ({ code, reason }) => {
      // These local-only codes cannot be transmitted in a WebSocket Close frame.
      finish([1005, 1006, 1015].includes(code) ? 1011 : code, reason)
    })
    socket.addEventListener('error', () => finish(1011, 'connection_failed'))
  }
  server.accept()
  remote.accept()
  return upgradeResponse(client)
}
