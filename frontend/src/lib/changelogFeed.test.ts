import { CHANGELOG_DATA } from '@/pages/ChangelogPage/data'
import { getChangelogFeed } from '@/pages/ChangelogPage/feed'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { buildDesktopCsp } from '../../../desktop/src/csp'
import {
  CHANGELOG_CACHE_KEY,
  CHANGELOG_FEED_URL,
  ChangelogHttpError,
  changelogFeedSchema,
  fetchRecentChangelog,
  readChangelogCache,
  retryChangelog,
} from './changelogFeed'

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal('fetch', vi.fn())
})
afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

function respond(body: unknown) {
  vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify(body)))
}

describe('changelog feed contract', () => {
  it('publishes complete website history and valid stable permalinks, not a three-entry export', () => {
    const feed = getChangelogFeed()
    expect(changelogFeedSchema.safeParse(feed).success).toBe(true)
    expect(feed.items).toHaveLength(CHANGELOG_DATA.length)
    for (const [index, entry] of [...CHANGELOG_DATA].reverse().entries()) {
      const published = feed.items[index]
      expect(published.title).toBe(entry.title)
      expect(published.url).toContain(`#release-${entry.version}`)
      expect(published.id).toBe(published.url)
      expect(published.content_text).toContain(entry.description)
      for (const group of entry.groups) {
        for (const item of group.items) expect(published.content_text).toContain(item.description)
      }
    }
  })

  it('selects the newest three even from unordered input, preserving publisher order for same-day entries', async () => {
    const feed = getChangelogFeed()
    const dates = ['2026-01-04', '2026-01-03', '2026-01-03', '2026-01-01']
    const items = feed.items.slice(0, 4).map((item, index) => ({
      ...item,
      date_published: `${dates[index]}T00:00:00.000Z`,
    }))
    const expected = items.slice(0, 3).map((item) => item.title)
    // Keep the same-day publisher order while moving the older entry first.
    respond({
      ...feed,
      items: [items[3], ...items.slice(0, 3)],
    })
    const snapshot = await fetchRecentChangelog()
    expect(snapshot.releases.map((item) => item.title)).toEqual(expected)
    expect(readChangelogCache()).toEqual(snapshot)
    expect(JSON.stringify(snapshot)).not.toContain('content_text')
  })

  it.each([
    ['invalid timestamp', { date_published: 'not-a-date' }],
    ['script link', { url: 'javascript:alert(1)' }],
    ['foreign host', { url: 'https://example.com/changelog' }],
    ['credential link', { url: 'https://user:password@vestry-changelog.vercel.app/changelog' }],
  ])('rejects %s without replacing good cache', async (_label, patch) => {
    respond(getChangelogFeed())
    await fetchRecentChangelog()
    const before = localStorage.getItem(CHANGELOG_CACHE_KEY)
    const feed = getChangelogFeed()
    Object.assign(feed.items[0], patch)
    respond(feed)
    await expect(fetchRecentChangelog()).rejects.toThrow()
    expect(localStorage.getItem(CHANGELOG_CACHE_KEY)).toBe(before)
  })

  it('rejects duplicate identities and unsupported feed versions', () => {
    const feed = getChangelogFeed()
    expect(
      changelogFeedSchema.safeParse({
        ...feed,
        items: [feed.items[0], feed.items[0]],
      }).success
    ).toBe(false)
    expect(changelogFeedSchema.safeParse({ ...feed, version: 'unknown' }).success).toBe(false)
  })

  it('rejects an empty remote feed without erasing the last successful response', async () => {
    respond(getChangelogFeed())
    const saved = await fetchRecentChangelog()
    respond({ ...getChangelogFeed(), items: [] })
    await expect(fetchRecentChangelog()).rejects.toThrow()
    expect(readChangelogCache()).toEqual(saved)
  })

  it('keeps old valid history and treats future cache timestamps as stale after clock changes', () => {
    const releases = getChangelogFeed().items.slice(0, 3)
    localStorage.setItem(CHANGELOG_CACHE_KEY, JSON.stringify({ fetchedAt: 1, releases }))
    expect(readChangelogCache()?.releases).toHaveLength(3)
    localStorage.setItem(
      CHANGELOG_CACHE_KEY,
      JSON.stringify({ fetchedAt: Date.now() + 100000, releases })
    )
    expect(readChangelogCache()?.fetchedAt).toBeLessThan(Date.now())
    expect(readChangelogCache()?.releases).toHaveLength(3)
  })

  it('tolerates inaccessible storage and invalid saved responses', async () => {
    for (const data of [
      'broken',
      '{}',
      JSON.stringify({ releases: [], fetchedAt: 1 }),
      JSON.stringify({ releases: [], fetchedAt: Date.now() + 1000 }),
    ]) {
      localStorage.setItem(CHANGELOG_CACHE_KEY, data)
      expect(readChangelogCache()).toBeUndefined()
    }
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('disabled')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('full')
    })
    expect(readChangelogCache()).toBeUndefined()
    respond(getChangelogFeed())
    expect((await fetchRecentChangelog()).releases).toHaveLength(3)
  })

  it('cancels a request without writing its result into persistent cache', async () => {
    const controller = new AbortController()
    respond(getChangelogFeed())
    const promise = fetchRecentChangelog(controller.signal)
    controller.abort()
    await expect(promise).rejects.toMatchObject({ name: 'AbortError' })
    expect(localStorage.getItem(CHANGELOG_CACHE_KEY)).toBeNull()
    expect(vi.mocked(fetch).mock.calls[0][1]?.signal?.aborted).toBe(true)
  })

  it('bounds stalled requests and only retries transient failures once', async () => {
    const timeout = new AbortController()
    const timeoutSpy = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(timeout.signal)
    vi.mocked(fetch).mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(init.signal?.reason))
        })
    )
    const pending = fetchRecentChangelog()
    timeout.abort(new DOMException('Timed out', 'TimeoutError'))
    await expect(pending).rejects.toMatchObject({ name: 'TimeoutError' })
    expect(timeoutSpy).toHaveBeenCalledWith(8000)
    expect(retryChangelog(0, new ChangelogHttpError(503))).toBe(true)
    expect(retryChangelog(1, new ChangelogHttpError(503))).toBe(false)
    expect(retryChangelog(0, new ChangelogHttpError(429))).toBe(true)
    expect(retryChangelog(0, new ChangelogHttpError(404))).toBe(false)
    expect(retryChangelog(0, new SyntaxError('bad JSON'))).toBe(false)
    expect(retryChangelog(0, new DOMException('cancel', 'AbortError'))).toBe(false)
  })

  it('permits the remote feed in desktop CSP without broad HTTPS access', () => {
    const connect = buildDesktopCsp()
      .split('; ')
      .find((part) => part.startsWith('connect-src'))
    expect(connect?.split(' ')).toContain(new URL(CHANGELOG_FEED_URL).origin)
    expect(connect?.split(' ')).not.toContain('https:')
  })
})
