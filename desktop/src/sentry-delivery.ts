import { prepareAutomaticItems } from '../../packages/telemetry/sentry'
import { randomUUID } from 'node:crypto'
import * as fs from 'node:fs/promises'
import { join } from 'node:path'
import { envelopeItemTypeToDataCategory, isRateLimited, parseEnvelope, serializeEnvelope, updateRateLimits, type BaseTransportOptions, type Envelope, type Transport } from '@sentry/core'

type EventRef = { event_id?: string }
interface DeliveryPolicy {
  queued(event: EventRef): void
  afterSend(event: EventRef, response: { statusCode?: number }): void
  discarded(event: EventRef): void
  reset(): void
}

const eventRef = (env: Envelope): EventRef => ({ event_id: 'event_id' in env[0] && typeof env[0].event_id === 'string' ? env[0].event_id : undefined })
const missing = (error: unknown) => (error as NodeJS.ErrnoException)?.code === 'ENOENT'
const bodyName = /^technical-(\d{13})-\d+-([a-f\d]{32}|none)-[a-f\d]{32}\.envelope$/

// The native SDK store removes a body before retrying and reports neither a
// full queue nor disk write failures. Keep the full SDK envelope until the
// underlying Electron transport returns, including across Electron restarts.
export function desktopSentryDelivery(
  directory: string, consent: () => boolean, policy: DeliveryPolicy, capacity = 30
) {
  let serial = Promise.resolve()
  let migrated = false
  let sequence = 0
  let generation = 0
  let resume = () => {}
  let readRetry: NodeJS.Timeout | undefined
  let retryDelay = 5000
  let lease: { envelope: Envelope; file: string } | undefined
  const generations = new WeakMap<Envelope, number>()

  function exclusive<T>(task: () => Promise<T>): Promise<T> {
    const work = serial.then(task)
    serial = work.then(() => {}, () => {})
    return work
  }

  async function files() {
    let names: string[]
    try { names = await fs.readdir(directory) }
    catch (error) { if (missing(error)) return []; throw error }
    const keep: string[] = []
    for (const name of names.sort()) {
      // Older queues can contain entire financial documents. Never replay them.
      if ((!migrated && (name === 'queue-v2.json' || /^[a-f\d]{32}$/.test(name) || /^\d{13}-.*\.envelope$/.test(name))) ||
          /^[a-f\d]{32}\.tmp$/.test(name)) {
        policy.discarded({ event_id: name.split('-')[2] })
        await fs.unlink(join(directory, name))
        continue
      }
      const match = bodyName.exec(name)
      if (!match) continue
      if (Date.now() - Number(match[1]) < 30 * 86400_000 || name === lease?.file) {
        keep.push(name)
      } else {
        await fs.unlink(join(directory, name))
        policy.discarded({ event_id: match[2] })
      }
    }
    migrated = true
    return keep
  }

  function allowed(env: Envelope) {
    prepareAutomaticItems(env[1])
    if (!env[1].length) return false
    if (!generations.has(env)) generations.set(env, generation)
    return consent() && generations.get(env) === generation && env[1].every(([item]) => item.type === 'event' || item.type === 'client_report')
  }

  const store = {
    push: (env: Envelope) => exclusive(async () => {
      const event = eventRef(env)
      const nonce = randomUUID().replace(/-/g, '')
      const temporary = join(directory, nonce + '.tmp')
      try {
        if (!allowed(env) || (await files()).length >= capacity) { policy.discarded(event); return }
        await fs.mkdir(directory, { recursive: true, mode: 0o700 })
        const id = /^[a-f\d]{32}$/.test(event.event_id ?? '') ? event.event_id : 'none'
        const file = `technical-${Date.now()}-${String(sequence++).padStart(10, '0')}-${id}-${nonce}.envelope`
        await fs.writeFile(temporary, serializeEnvelope(env), { mode: 0o600 })
        await fs.rename(temporary, join(directory, file))
        if (allowed(env)) policy.queued(event)
      } catch (error) {
        policy.discarded(event)
        throw error
      } finally {
        await fs.rm(temporary, { force: true }).catch(() => {})
      }
    }),
    shift: () => {
      const started = generation
      return exclusive(async () => {
        if (lease || !consent() || started !== generation) return
        for (const file of await files()) {
          try {
            const envelope = parseEnvelope(await fs.readFile(join(directory, file)))
            if (!envelope[0] || !envelope[1].length) throw new SyntaxError('Empty queued Sentry envelope')
            if (!consent() || started !== generation) return
            generations.set(envelope, started)
            policy.queued(eventRef(envelope))
            lease = { envelope, file }
            retryDelay = 5000
            return envelope
          } catch (error) {
            if (!(error instanceof SyntaxError) && !missing(error)) throw error
            await fs.rm(join(directory, file), { force: true })
            policy.discarded({ event_id: bodyName.exec(file)?.[2] })
          }
        }
        retryDelay = 5000
      }).catch(() => {
        // SDK timers do not catch a rejected shift or reschedule an empty one.
        if (!readRetry && consent()) {
          readRetry = setTimeout(() => { readRetry = undefined; resume() }, retryDelay)
          readRetry.unref()
          retryDelay = Math.min(retryDelay * 2, 3600_000)
        }
        return undefined
      })
    },
    unshift: (env: Envelope) => exclusive(async () => {
      // A failed replay still has its original durable body.
      if (lease?.envelope === env) lease = undefined
    }),
  }

  function observe<Base extends BaseTransportOptions>(create: (options: Base) => Transport) {
    return (options: Base): Transport => {
      const base = create(options)
      let limits = {}
      return {
        flush: timeout => base.flush(timeout),
        send: async env => {
          if (!allowed(env)) throw new Error('Crash report consent was withdrawn')
          const limited = env[1].some(([item]) => isRateLimited(limits, envelopeItemTypeToDataCategory(item.type)))
          if (limited) {
            for (const [item] of env[1]) options.recordDroppedEvent('ratelimit_backoff', envelopeItemTypeToDataCategory(item.type))
          }
          const response = limited ? { statusCode: 429 } : await base.send(env)
          const status = response.statusCode ?? 0
          if (!limited) limits = updateRateLimits(limits, response)
          // An empty base response means the SDK buffer dropped the request.
          // Throwing delegates retention and exponential backoff to the SDK.
          if (!status || status === 408 || status >= 500) {
            throw new Error(`Sentry delivery deferred (${status})`)
          }
          if (allowed(env)) policy.afterSend(eventRef(env), response)
          const replayed = lease?.envelope === env
          if (replayed) await exclusive(async () => {
            if (lease?.envelope !== env) return
            await fs.rm(join(directory, lease.file), { force: true })
            lease = undefined
          })
          // A rejected replay would otherwise leave the next queued body idle.
          if (replayed && status >= 400 && !response.headers?.['retry-after'] && !response.headers?.['x-sentry-rate-limits']) resume()
          return response
        },
      }
    }
  }

  return {
    observe, store, allowed,
    onResume: (callback: () => void) => { resume = callback },
    revoke: () => {
      generation++
      clearTimeout(readRetry)
      readRetry = undefined
      retryDelay = 5000
      policy.reset()
      return exclusive(async () => {
        lease = undefined
        await fs.rm(directory, { recursive: true, force: true })
        migrated = true
      })
    },
  }
}
