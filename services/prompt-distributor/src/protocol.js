import contract from './contract.json' with { type: 'json' }

export const IDS = Object.keys(contract).sort()
export const NAMES = IDS.map(id => contract[id].name)
export const MAX_BYTES = 1_000_000
const encoder = new TextEncoder()

// Only fixed diagnostic codes may cross the provider boundary into logs.
export function failureCode(error) {
  const code = error?.message
  if (typeof code === 'string' && (/^upstream_http_\d{3}$/.test(code) ||
      ['configuration_invalid', 'incompatible_prompt', 'invalid_prompt',
        'incompatible_variables', 'incompatible_bundle', 'invalid_identities',
        'body_too_large', 'empty_body', 'upstream_timeout',
        'upstream_invalid_json'].includes(code))) return code
  if (error?.name === 'AbortError') return 'upstream_timeout'
  if (error instanceof SyntaxError) return 'upstream_invalid_json'
  return 'upstream_request_failed'
}

export async function boundedJson(response, maxBytes = MAX_BYTES) {
  const reader = response.body?.getReader()
  if (!reader) throw new Error('empty_body')
  const chunks = []
  let length = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      length += value.length
      if (length > maxBytes) throw new Error('body_too_large')
      chunks.push(value)
    }
  } finally {
    await reader.cancel()
  }
  const bytes = new Uint8Array(length)
  let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  return { bytes, value: JSON.parse(new TextDecoder().decode(bytes)) }
}

export function validatePrompt(id, payload, label) {
  if (payload?.name !== contract[id].name || payload.type !== 'text' ||
      payload.config?.vestry_contract !== 1 || !payload.labels?.includes(label)) {
    throw new Error('incompatible_prompt')
  }
  return validateRevision({ prompt_id: id, version: payload.version, text: payload.prompt })
}

function validateRevision(p) {
  if (!IDS.includes(p.prompt_id) || !Number.isSafeInteger(p.version) || p.version < 1 ||
      typeof p.text !== 'string' || !p.text.trim() || p.text.length > 100_000 ||
      p.text.includes('@@@langfusePrompt:')) throw new Error('invalid_prompt')
  const variables = [...new Set([...p.text.matchAll(/{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}/g)].map(m => m[1]))].sort()
  if (JSON.stringify(variables) !== JSON.stringify(contract[p.prompt_id].variables)) throw new Error('incompatible_variables')
  return { prompt_id: p.prompt_id, version: p.version, text: p.text }
}

export function validateBundle(bundle, label) {
  if (bundle?.contract_version !== 1 || bundle.label !== label ||
      !Array.isArray(bundle.prompts) || bundle.prompts.length !== IDS.length) throw new Error('incompatible_bundle')
  const prompts = bundle.prompts.map(validateRevision).sort((a, b) => a.prompt_id.localeCompare(b.prompt_id))
  if (JSON.stringify(prompts.map(p => p.prompt_id)) !== JSON.stringify(IDS)) throw new Error('invalid_identities')
  return { contract_version: 1, label, prompts }
}

export async function digest(value) {
  const bytes = await crypto.subtle.digest('SHA-256', encoder.encode(value))
  return [...new Uint8Array(bytes)].map(v => v.toString(16).padStart(2, '0')).join('')
}

export async function verifySignature(bytes, header, secret, now = Date.now()) {
  if (!secret || !header) return false
  const pieces = Object.fromEntries(header.split(',').map(p => p.trim().split('=')))
  const timestamp = Number(pieces.t)
  if (!/^\d+$/.test(pieces.t ?? '') || !Number.isSafeInteger(timestamp) ||
      Math.abs(now / 1000 - timestamp) > 300 || !/^[a-f0-9]{64}$/.test(pieces.v1 ?? '')) return false
  const key = await crypto.subtle.importKey('raw', encoder.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify'])
  const prefix = encoder.encode(`${pieces.t}.`)
  const message = new Uint8Array(prefix.length + bytes.length)
  message.set(prefix); message.set(bytes, prefix.length)
  const signature = Uint8Array.from(pieces.v1.match(/../g), h => parseInt(h, 16))
  return crypto.subtle.verify('HMAC', key, signature, message)
}

export async function fetchRelease(env) {
  const host = new URL(env.LANGFUSE_BASE_URL)
  if (host.protocol !== 'https:' || host.username || host.password || host.search || host.hash ||
      !env.LANGFUSE_PUBLIC_KEY || !env.LANGFUSE_SECRET_KEY) throw new Error('configuration_invalid')
  const auth = `Basic ${btoa(`${env.LANGFUSE_PUBLIC_KEY}:${env.LANGFUSE_SECRET_KEY}`)}`
  const fetched = await Promise.allSettled(IDS.map(async id => {
    const name = contract[id].name
    const url = new URL(`/api/public/v2/prompts/${encodeURIComponent(name)}`, host)
    url.searchParams.set('label', env.PROMPT_LABEL)
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), 8000)
    try {
      // workerd rejects redirect: 'error'. Manual + !ok rejects 3xx without
      // forwarding project credentials to a redirect target.
      const response = await fetch(url, { headers: { Authorization: auth }, redirect: 'manual', signal: controller.signal })
      if (!response.ok) {
        await response.body?.cancel()
        throw new Error(`upstream_http_${response.status}`)
      }
      return validatePrompt(id, (await boundedJson(response)).value, env.PROMPT_LABEL)
    } finally {
      // A lingering timeout prevents DO hibernation even after fetch completes.
      clearTimeout(timeout)
    }
  }))
  const failed = fetched.find(r => r.status === 'rejected')
  if (failed) throw new Error(failureCode(failed.reason))
  return validateBundle({ contract_version: 1, label: env.PROMPT_LABEL, prompts: fetched.map(r => r.value) }, env.PROMPT_LABEL)
}
