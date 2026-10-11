import { z } from 'zod'

export const CHANGELOG_URL = 'https://vestry-changelog.vercel.app/changelog'
export const CHANGELOG_FEED_URL = 'https://vestry-changelog.vercel.app/feed.json'
export const CHANGELOG_FEED_VERSION = 'https://jsonfeed.org/version/1.1'
export const CHANGELOG_CACHE_KEY = `vestry:changelog:v1:${CHANGELOG_FEED_URL}`
export const CHANGELOG_STALE_TIME = 60_000

export function releaseAnchor(version: string) {
  return `release-${encodeURIComponent(version)}`
}

const releaseSchema = z.object({
  id: z.string().min(1),
  title: z.string().trim().min(1),
  date_published: z.string().datetime({ offset: true }),
  url: z
    .string()
    .url()
    .refine((value) => {
      const url = new URL(value)
      return (
        url.origin === new URL(CHANGELOG_URL).origin &&
        url.pathname === '/changelog' &&
        !url.username &&
        !url.password
      )
    }, 'Release links must point to the changelog'),
})

export const changelogFeedSchema = z
  .object({
    version: z.literal(CHANGELOG_FEED_VERSION),
    title: z.string().min(1),
    items: z.array(releaseSchema.extend({ content_text: z.string() })).min(1),
  })
  .refine(
    ({ items }) => new Set(items.map((item) => item.id)).size === items.length,
    'Release IDs must be unique'
  )

const snapshotSchema = z.object({
  fetchedAt: z.number().int().positive(),
  releases: z.array(releaseSchema).min(1).max(3),
})

export type ChangelogSnapshot = z.infer<typeof snapshotSchema>

export function readChangelogCache(): ChangelogSnapshot | undefined {
  try {
    const raw = localStorage.getItem(CHANGELOG_CACHE_KEY)
    if (!raw) return undefined
    const snapshot = snapshotSchema.parse(JSON.parse(raw))
    // Stale history remains useful offline. A clock change should trigger a refresh,
    // not discard the last successful response or pin it as fresh in the future.
    if (snapshot.fetchedAt > Date.now()) snapshot.fetchedAt = Date.now() - CHANGELOG_STALE_TIME
    return snapshot
  } catch {
    // Corrupt or unavailable browser storage must not prevent a network refresh.
    return undefined
  }
}

export class ChangelogHttpError extends Error {
  readonly status: number

  constructor(status: number) {
    super(`Changelog request failed (${status})`)
    this.status = status
  }
}

export function retryChangelog(failureCount: number, error: Error) {
  if (failureCount >= 1) return false
  if (error instanceof ChangelogHttpError) return error.status === 429 || error.status >= 500
  return error instanceof TypeError || error.name === 'TimeoutError'
}

export async function fetchRecentChangelog(signal?: AbortSignal): Promise<ChangelogSnapshot> {
  const timeout = AbortSignal.timeout(8_000)
  const requestSignal = signal ? AbortSignal.any([signal, timeout]) : timeout
  // The browser owns ETag/Last-Modified revalidation; do not maintain a second HTTP cache.
  const response = await fetch(CHANGELOG_FEED_URL, {
    signal: requestSignal,
    credentials: 'omit',
    headers: { Accept: 'application/feed+json, application/json' },
    cache: 'no-cache',
  })
  if (!response.ok) throw new ChangelogHttpError(response.status)
  const feed = changelogFeedSchema.parse(await response.json())
  requestSignal.throwIfAborted()
  const snapshot = {
    fetchedAt: Date.now(),
    releases: [...feed.items]
      .sort((a, b) => Date.parse(b.date_published) - Date.parse(a.date_published))
      .slice(0, 3)
      .map(({ content_text: Content, ...release }) => release),
  }
  try {
    localStorage.setItem(CHANGELOG_CACHE_KEY, JSON.stringify(snapshot))
  } catch {
    // Storage can be disabled or full; the successful response still reaches the UI.
  }
  return snapshot
}
