import type { Notification } from '@/shared/api/generated/model'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import NotificationsPage from './NotificationsPage'
import { notificationKeys } from './hooks'

const { fetcher } = vi.hoisted(() => ({ fetcher: vi.fn() }))
vi.mock('@/shared/api', () => ({ customFetch: fetcher }))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'owner', authenticated: true } }),
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/hooks/usePrefersReducedMotion', () => ({ usePrefersReducedMotion: () => true }))

vi.mock('@/components/transactions/api', () => ({
  useTransactionsList: () => ({ data: { transactions: [] }, isPending: false }),
  useTransactionsInfiniteList: () => ({ data: { pages: [] }, isPending: false }),
  useTransactionAccounts: () => ({ data: { source_accounts: [] } }),
}))
vi.mock('@/shared/api/generated/endpoints/transactions/transactions', () => ({
  useGetTransactionTransactionsTransactionIdGet: () => ({ data: undefined }),
}))

const first: Notification = {
  id: 1,
  event_key: 'subscription:1',
  title: 'Spotify',
  body: 'HKD 68 · Subscription payment posted',
  category: 'subscription',
  severity: 'info',
  href: '/transactions?transaction_id=tx1',
  occurred_at: '2026-10-14T03:00:00Z',
  read_at: null,
}
const second: Notification = {
  ...first,
  id: 2,
  event_key: 'budget:1',
  title: 'Budget nearing limit',
  body: 'HKD 800 of 1000',
  category: 'budget',
  severity: 'warning',
  href: '/budgeting',
}
let rows: Notification[]
function setup(href = '/notifications') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const rendered = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[href]}>
        <NotificationsPage />
      </MemoryRouter>
    </QueryClientProvider>
  )
  return { client, ...rendered }
}

beforeEach(() => {
  rows = [first, second]
  fetcher.mockReset()
  fetcher.mockImplementation(async (url: string, options?: RequestInit) => {
    if (options?.method === 'PATCH') {
      const update = JSON.parse(options.body as string)
      rows = rows.map((row) =>
        update.ids.includes(row.id)
          ? { ...row, read_at: update.read ? '2026-10-14T04:00:00Z' : null }
          : row
      )
      return { success: true }
    }
    const params = new URL(url, 'https://vestry.test').searchParams
    return {
      items: rows.filter(
        (row) =>
          (!params.getAll('category').length || params.getAll('category').includes(row.category)) &&
          (params.get('unread') !== 'true' || !row.read_at)
      ),
      next_cursor: null,
      unread_count: rows.filter((row) => !row.read_at).length,
    }
  })
})

describe('notification inbox', () => {
  it('shows the installment name and posted period in the inbox without loading each plan', async () => {
    rows = [{
      ...first, category: 'installment', title: 'Installment payment posted',
      body: 'Installment: 消费分期 (7/12)', source_id: 'plan-1',
    }]
    setup()
    const list = screen.getByRole('region', { name: 'Notification list' })
    const row = await within(list).findByRole('button', { name: /消费分期/ })
    expect(within(row).getByText('消费分期')).toBeVisible()
    expect(within(row).getByText('Payment 7 of 12 posted')).toBeVisible()
    expect(row).not.toHaveTextContent('Installment:')
    expect(row).not.toHaveTextContent('Installment payment posted')
    expect(fetcher.mock.calls.every(([url]) => !String(url).includes('/installments'))).toBe(true)
  })

  it('groups unread first, preserves order, and collapses each group independently', async () => {
    rows = [
      { ...second, read_at: '2026-10-14T04:00:00Z' },
      first,
      { ...first, id: 3, title: 'Another unread' },
    ]
    setup()
    const unreadGroup = await screen.findByRole('button', { name: 'Unread' })
    const readGroup = screen.getByRole('button', { name: 'Read' })
    const list = screen.getByRole('region', { name: 'Notification list' })
    expect(within(list).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Unread',
      expect.stringContaining('Spotify'),
      expect.stringContaining('Another unread'),
      'Read',
      expect.stringContaining('Budget nearing limit'),
    ])
    fireEvent.click(unreadGroup)
    expect(unreadGroup).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: /Spotify/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Budget nearing limit/ })).toBeVisible()
    fireEvent.click(readGroup)
    expect(screen.queryByRole('button', { name: /Budget nearing limit/ })).not.toBeInTheDocument()
    fireEvent.click(unreadGroup)
    expect(screen.getByRole('button', { name: /Spotify/ })).toBeVisible()
    expect(readGroup).toHaveAttribute('aria-expanded', 'false')
  })

  it('adds groups for new unread and keeps the read row in place through background refresh', async () => {
    rows = [{ ...second, read_at: '2026-10-14T04:00:00Z' }]
    const { client } = setup()
    const readRow = await screen.findByRole('button', { name: /Budget nearing limit/ })
    expect(screen.queryByRole('button', { name: 'Read' })).not.toBeInTheDocument()
    rows = [first, ...rows]
    await act(() => client.invalidateQueries({ queryKey: notificationKeys }))
    expect(await screen.findByRole('button', { name: 'Unread' })).toBeVisible()
    expect(screen.getByRole('button', { name: /Budget nearing limit/ })).toBe(readRow)
    const unreadRow = screen.getByRole('button', { name: /Spotify/ })
    fireEvent.click(unreadRow)
    await waitFor(() => expect(unreadRow).toHaveAttribute('data-read', 'true'))
    await act(() => client.invalidateQueries({ queryKey: notificationKeys }))
    expect(screen.getByRole('button', { name: 'Unread' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Read' })).toBeVisible()
    expect(screen.getByRole('button', { name: /Spotify/ })).toBe(unreadRow)
    expect(screen.getByRole('button', { name: /Budget nearing limit/ })).toBe(readRow)
    const list = screen.getByRole('region', { name: 'Notification list' })
    expect(within(list).getAllByRole('button').map((button) => button.getAttribute('aria-label') ?? button.textContent)).toEqual([
      'Unread', expect.stringContaining('Spotify'), 'Read', expect.stringContaining('Budget nearing limit'),
    ])
  })

  it('does not show an empty read group in the unread filter', async () => {
    setup('/notifications?unread=true')
    expect(await screen.findByRole('button', { name: 'Unread' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Read' })).not.toBeInTheDocument()
  })

  it('retains the selected row after the unread-only response removes it', async () => {
    const { client } = setup('/notifications?unread=true')
    const row = await screen.findByRole('button', { name: /Spotify/ })
    fireEvent.click(row)
    await waitFor(() => expect(row).toHaveAttribute('data-read', 'true'))
    await act(() => client.invalidateQueries({ queryKey: notificationKeys }))
    expect(screen.getByRole('button', { name: /Spotify/ })).toBe(row)
    expect(screen.getByRole('button', { name: 'Unread' })).toBeVisible()
  })

  it('keeps the active read title bright and dims it when another notification is selected', async () => {
    setup()
    const row = await screen.findByRole('button', { name: /Spotify/ })
    const title = within(row).getByText('Spotify')
    fireEvent.click(row)
    await waitFor(() => expect(row).toHaveAttribute('data-read', 'true'))
    expect(title).not.toHaveClass('opacity-80')
    fireEvent.click(screen.getByRole('button', { name: /Budget nearing limit/ }))
    expect(title).toHaveClass('opacity-80', 'dark:opacity-70')
  })

  it('does not remove the dot or change groups if marking read fails', async () => {
    setup()
    const row = await screen.findByRole('button', { name: /Spotify/ })
    fetcher.mockRejectedValueOnce(new Error('offline'))
    fireEvent.click(row)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not update read status')
    expect(row).toHaveAttribute('data-read', 'false')
    expect(within(row).getByText('Unread', { exact: true })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Unread' })).toBeVisible()
  })

  it('keeps the row and scroll container mounted during refresh and read updates', async () => {
    const { client } = setup()
    const row = await screen.findByRole('button', { name: /Spotify/ })
    const scroll = screen.getByRole('region', { name: 'Notification list' })
    scroll.scrollTop = 120
    await act(() => client.invalidateQueries({ queryKey: notificationKeys }))
    expect(screen.getByRole('button', { name: /Spotify/ })).toBe(row)
    expect(screen.getByRole('region', { name: 'Notification list' })).toBe(scroll)
    expect(scroll.scrollTop).toBe(120)
    fireEvent.click(row)
    await waitFor(() =>
      expect(fetcher).toHaveBeenCalledWith(
        '/notifications/read',
        expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ ids: [1], read: true }) })
      )
    )
    expect(screen.getByRole('button', { name: /Spotify/ })).toBe(row)
    expect(screen.queryByRole('link', { name: 'View transaction' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(screen.queryByText('Warning')).not.toBeInTheDocument()
  })

  it('retains loaded content while a new filter is pending', async () => {
    setup()
    const row = await screen.findByRole('button', { name: /Spotify/ })
    let resolve!: (value: unknown) => void
    fetcher.mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Filter notifications' }))
    fireEvent.click(screen.getByRole('button', { name: 'Budget' }))
    expect(screen.getByRole('button', { name: /Spotify/ })).toBe(row)
    expect(screen.queryByLabelText('Loading notifications')).not.toBeInTheDocument()
    await act(async () => resolve({ items: [second], next_cursor: null, unread_count: 2 }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: /Spotify/ })).not.toBeInTheDocument()
    )
    expect(screen.getByRole('button', { name: /Budget nearing limit/ })).toBeInTheDocument()
  })

  it('keeps the inbox visible on a refresh failure', async () => {
    const { client } = setup()
    const row = await screen.findByRole('button', { name: /Spotify/ })
    fetcher.mockRejectedValueOnce(new Error('offline'))
    await act(() => client.invalidateQueries({ queryKey: notificationKeys }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not refresh')
    expect(screen.getByRole('button', { name: /Spotify/ })).toBe(row)
  })
})

it('opens the shared context menu without marking a notification read', async () => {
  setup()
  const row = await screen.findByRole('button', { name: /Spotify/ })
  fireEvent.contextMenu(row, { clientX: 80, clientY: 90, button: 2 })
  expect(await screen.findByRole('menuitem', { name: /Mark as read/ })).toBeVisible()
  expect(fetcher.mock.calls.some(([, options]) => options?.method === 'PATCH')).toBe(false)
  fireEvent.click(screen.getByRole('menuitem', { name: /Mark as read/ }))
  await waitFor(() =>
    expect(fetcher).toHaveBeenCalledWith(
      '/notifications/read',
      expect.objectContaining({ method: 'PATCH' })
    )
  )
  expect(screen.getByRole('button', { name: /Spotify/ })).toBe(row)
})

it('keeps the parent menu open while entering the snooze submenu', async () => {
  setup()
  fireEvent.contextMenu(await screen.findByRole('button', { name: /Spotify/ }), { button: 2 })
  const snooze = await screen.findByRole('menuitem', { name: /Snooze/ })
  fireEvent.click(snooze)
  expect(await screen.findByRole('menuitem', { name: /An hour from now/ })).toBeVisible()
  expect(screen.getByRole('menuitem', { name: /Delete notification/ })).toBeVisible()
})

it('uses transaction filter chips and removes only the chosen condition', async () => {
  setup('/notifications?category=subscription&unread=true')
  await screen.findByRole('button', { name: /Spotify/ })
  const chip = screen.getByRole('button', { name: 'Remove Type filter' })
  expect(chip.closest('[data-transaction-filter-chip]')).not.toBeNull()
  expect(screen.queryByText('All types · Unread')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Clear' })).not.toBeInTheDocument()
  fireEvent.click(chip)
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Remove Type filter' })).not.toBeInTheDocument()
  )
  expect(screen.getByRole('button', { name: 'Unread only' })).toHaveAttribute(
    'aria-pressed',
    'true'
  )
  fireEvent.click(screen.getByRole('button', { name: 'Filter notifications' }))
  expect(await screen.findByRole('button', { name: 'Budget' })).toBeVisible()
})

it('toggles multiple types without closing the existing selection menu', async () => {
  setup()
  await screen.findByRole('button', { name: /Spotify/ })
  fireEvent.click(screen.getByRole('button', { name: 'Filter notifications' }))
  fireEvent.click(screen.getByRole('button', { name: 'Subscriptions' }))
  expect(screen.getByRole('button', { name: 'Budget' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Budget' }))
  await waitFor(() =>
    expect(
      fetcher.mock.calls.some(([url]) => {
        const values = new URL(url, 'https://vestry.test').searchParams.getAll('category')
        return values.includes('subscription') && values.includes('budget')
      })
    ).toBe(true)
  )
  expect(screen.getByText('is any of')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Change Type filter' })).toHaveTextContent(
    'Subscriptions, Budget'
  )
  fireEvent.click(screen.getByRole('button', { name: 'Subscriptions' }))
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Change Type filter' })).toHaveTextContent('Budget')
  )
  expect(screen.getByRole('button', { name: 'All types' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'All types' }))
  expect(screen.queryByRole('button', { name: 'Remove Type filter' })).not.toBeInTheDocument()
})

it('returns from the centered unread empty state to all notifications', async () => {
  rows = rows.map((row) => ({ ...row, read_at: '2026-10-14T04:00:00Z' }))
  setup('/notifications?unread=true')
  expect(await screen.findByText('No unreads')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Unread only' })).toHaveAttribute(
    'aria-pressed',
    'true'
  )
  fireEvent.click(screen.getByRole('button', { name: 'Show all notifications' }))
  expect(await screen.findByRole('button', { name: /Spotify/ })).toBeVisible()
  expect(screen.getByRole('button', { name: 'Unread only' })).toHaveAttribute(
    'aria-pressed',
    'false'
  )
})

it('renders renewal name, payment date and historical amount without a plan line', async () => {
  rows = [
    {
      ...first,
      title: 'ChatGPT',
      body: 'Legacy payment description',
      payment_amount: 200,
      payment_currency: 'USD',
      payment_date: '2026-10-20',
    },
  ]
  setup()
  expect(await screen.findByText('ChatGPT')).toBeInTheDocument()
  expect(screen.getByText(/Renewed /)).toHaveTextContent('October 20')
  expect(screen.getByLabelText('200.00 USD')).toBeInTheDocument()
  expect(screen.queryByText('Legacy payment description')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /ChatGPT/ }))
  expect(await screen.findByRole('heading', { name: 'ChatGPT' })).toBeInTheDocument()
  expect(screen.getAllByLabelText('200.00 USD')).toHaveLength(2)
  expect(screen.queryByRole('link', { name: 'View transaction' })).not.toBeInTheDocument()
})


it('preserves the detail panel shell when switching notifications', async () => {
  rows = [{ ...first, category: 'budget' }, second]
  const { client } = setup()
  fireEvent.click(await screen.findByRole('button', { name: /Spotify/ }))
  const title = await screen.findByRole('heading', { name: 'Spotify' })
  const content = title.closest('section[aria-label="Notification details"]')
  fireEvent.click(screen.getByRole('button', { name: /Budget nearing limit/ }))
  const nextTitle = await screen.findByRole('heading', { name: 'Budget nearing limit' })
  expect(nextTitle.closest('section[aria-label="Notification details"]')).toBe(content)
  expect(content?.querySelector('[style*="opacity: 0"]')).toBeNull()
  client.clear()
})


it.each([true, false])('toggles a notification from read=%s and updates the unread indicator', async (initialRead) => {
  rows = [{ ...first, read_at: initialRead ? '2026-10-14T04:00:00Z' : null }]
  setup()
  const row = await screen.findByRole('button', { name: /Spotify/ })
  fireEvent.contextMenu(row, { button: 2 })
  fireEvent.click(await screen.findByRole('menuitem', {
    name: initialRead ? 'Mark as unread' : 'Mark as read', exact: true,
  }))
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith(
    '/notifications/read',
    expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ ids: [1], read: !initialRead }) })
  ))
  await waitFor(() => expect(row).toHaveAttribute('data-read', String(!initialRead)))
  expect(within(row).getByText(initialRead ? 'Unread' : 'Read', { exact: true })).toBeInTheDocument()
  fireEvent.contextMenu(row, { button: 2 })
  expect(await screen.findByRole('menuitem', {
    name: initialRead ? 'Mark as read' : 'Mark as unread', exact: true,
  })).toBeVisible()
})
