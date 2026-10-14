import { CHANGELOG_CACHE_KEY, CHANGELOG_FEED_URL, CHANGELOG_STALE_TIME } from '@/lib/changelogFeed'
import { getChangelogFeed } from '@/pages/ChangelogPage/feed'
import { QueryClient, QueryClientProvider, onlineManager } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { HelpWhatsNew } from './HelpWhatsNew'

const latestTitle = 'Settings, Memory history, and clearer usage'

function showUpdates(onSelect = vi.fn()) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const view = render(
    <QueryClientProvider client={client}>
      <HelpWhatsNew onSelect={onSelect} />
    </QueryClientProvider>
  )
  return { ...view, client }
}

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation(async () => new Response(JSON.stringify(getChangelogFeed())))
  )
})

afterEach(() => {
  onlineManager.setOnline(true)
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('HelpWhatsNew', () => {
  it('loads the latest three published entries in release order with their real dates', async () => {
    showUpdates()
    await screen.findByRole('button', { name: latestTitle })
    const rows = screen.getAllByRole('button')
    expect(rows.map((row) => row.textContent)).toEqual([
      `${latestTitle}12 Oct`,
      'Appearance, batch bookkeeping, and conversation navigation10 Oct',
      'Memory progress and first-goal setup8 Oct',
      'Full changelog',
    ])
    expect(within(rows[0]).getByText('12 Oct')).toHaveAttribute(
      'datetime',
      '2026-10-12T00:00:00.000Z'
    )
  })

  it('uses the shared scrolling title for overflow while leaving the release date fixed', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(100)
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(240)
    showUpdates()
    const row = await screen.findByRole('button', { name: latestTitle })
    const title = row.querySelector('.sidebar-title')
    expect(title).toHaveAttribute('data-overflowing', 'true')
    expect(title).toHaveAttribute('data-marquee-enabled', 'true')
    expect(title?.querySelector('.sidebar-title-clip')).toHaveStyle({ '--marquee-scroll-distance': '140px' })
    expect(title).not.toContainElement(within(row).getByText('12 Oct'))
    expect(within(row).getAllByText(latestTitle)).toHaveLength(1)
  })

  it('closes the menu before opening the canonical changelog from either entry point', async () => {
    const onSelect = vi.fn()
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    showUpdates(onSelect)
    fireEvent.click(await screen.findByRole('button', { name: latestTitle }))
    expect(open).toHaveBeenLastCalledWith(
      'https://vestry-changelog.vercel.app/changelog#release-0.3.1',
      '_blank',
      'noopener,noreferrer'
    )
    expect(onSelect.mock.invocationCallOrder[0]).toBeLessThan(open.mock.invocationCallOrder[0])
    fireEvent.click(screen.getByRole('button', { name: 'Full changelog' }))
    expect(onSelect).toHaveBeenCalledTimes(2)
    expect(open).toHaveBeenCalledTimes(2)
    expect(open).toHaveBeenLastCalledWith(
      'https://vestry-changelog.vercel.app/changelog',
      '_blank',
      'noopener,noreferrer'
    )
  })

  it('replaces bundled summaries with newly published remote releases', async () => {
    const feed = getChangelogFeed()
    feed.items.unshift({
      ...feed.items[0],
      id: 'future-release',
      url: 'https://vestry-changelog.vercel.app/changelog#future',
      title: 'Published after this app shipped',
      date_published: '2027-01-01T00:00:00Z',
    })
    vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify(feed)))
    showUpdates()
    await screen.findByRole('button', {
      name: 'Published after this app shipped',
    })
    expect(
      screen.queryByRole('button', { name: 'Memory progress and first-goal setup' })
    ).not.toBeInTheDocument()
  })

  it('refreshes stale saved releases without unmounting them, and persists the new result', async () => {
    const old = getChangelogFeed().items[0]
    localStorage.setItem(
      CHANGELOG_CACHE_KEY,
      JSON.stringify({
        fetchedAt: Date.now() - CHANGELOG_STALE_TIME - 1,
        releases: [{ ...old, title: 'Previously fetched update' }],
      })
    )
    let resolve!: (response: Response) => void
    vi.mocked(fetch).mockReturnValue(
      new Promise((done) => {
        resolve = done
      })
    )
    showUpdates()
    const row = screen.getByRole('button', {
      name: 'Previously fetched update',
    })
    expect(row).toBeInTheDocument()
    expect(screen.queryByText('Loading updates…')).not.toBeInTheDocument()
    resolve(new Response(JSON.stringify(getChangelogFeed())))
    await screen.findByRole('button', { name: latestTitle })
    expect(
      screen.queryByRole('button', { name: 'Previously fetched update' })
    ).not.toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem(CHANGELOG_CACHE_KEY) || '{}').releases[0].title).toBe(
      latestTitle
    )
  })

  it('keeps saved updates on refresh failure and recovers after reopening', async () => {
    const old = getChangelogFeed().items[0]
    localStorage.setItem(
      CHANGELOG_CACHE_KEY,
      JSON.stringify({
        fetchedAt: Date.now() - CHANGELOG_STALE_TIME - 1,
        releases: [old],
      })
    )
    vi.mocked(fetch).mockResolvedValueOnce(new Response('missing', { status: 404 }))
    const first = showUpdates()
    const row = screen.getByRole('button', { name: latestTitle })
    await waitFor(() => expect(first.client.isFetching()).toBe(0))
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: latestTitle })).toBe(row)
    first.unmount()
    showUpdates()
    await waitFor(() => expect(screen.getAllByRole('button')).toHaveLength(4))
    expect(screen.queryByText('Showing saved updates. Unable to refresh.')).not.toBeInTheDocument()
  })

  it('does not request fresh saved data again on every menu open', async () => {
    const first = showUpdates()
    await waitFor(() => expect(first.client.isFetching()).toBe(0))
    first.unmount()
    showUpdates()
    expect(screen.getByRole('button', { name: latestTitle })).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledWith(
      CHANGELOG_FEED_URL,
      expect.objectContaining({ credentials: 'omit', cache: 'no-cache' })
    )
  })

  it.each([
    '<html>Deployment missing</html>',
    JSON.stringify({ ...getChangelogFeed(), items: [] }),
  ])('keeps bundled summaries visible during a cold-start failure', async (body) => {
    vi.mocked(fetch).mockResolvedValue(new Response(body))
    const view = showUpdates()
    const row = screen.getByRole('button', { name: latestTitle })
    expect(screen.getAllByRole('button')).toHaveLength(4)
    await waitFor(() => expect(view.client.isFetching()).toBe(0))
    expect(screen.getByRole('button', { name: latestTitle })).toBe(row)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(
      screen.queryByText(/unavailable|unable to refresh|loading updates/i)
    ).not.toBeInTheDocument()
  })

  it('shows bundled summaries immediately offline and refreshes when connectivity returns', async () => {
    const feed = getChangelogFeed()
    feed.items[0].title = 'New online update'
    vi.mocked(fetch).mockResolvedValue(new Response(JSON.stringify(feed)))
    onlineManager.setOnline(false)
    showUpdates()
    expect(screen.getByRole('button', { name: latestTitle })).toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(4)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
    onlineManager.setOnline(true)
    await screen.findByRole('button', { name: 'New online update' })
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('retains long-offline successful data in preference to bundled summaries', () => {
    localStorage.setItem(
      CHANGELOG_CACHE_KEY,
      JSON.stringify({
        fetchedAt: Date.now() - 90 * 24 * 60 * 60_000,
        releases: getChangelogFeed()
          .items.slice(0, 3)
          .map((item) => ({ ...item, title: `Saved ${item.title}` })),
      })
    )
    onlineManager.setOnline(false)
    showUpdates()
    expect(screen.getByRole('button', { name: `Saved ${latestTitle}` })).toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(4)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it.each(['corrupt', 'disabled'])('uses bundled summaries when storage is %s', (storage) => {
    if (storage === 'corrupt') localStorage.setItem(CHANGELOG_CACHE_KEY, 'broken')
    else
      vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
        throw new Error('disabled')
      })
    onlineManager.setOnline(false)
    showUpdates()
    expect(screen.getByRole('button', { name: latestTitle })).toBeInTheDocument()
    expect(screen.getAllByRole('button')).toHaveLength(4)
  })
})
