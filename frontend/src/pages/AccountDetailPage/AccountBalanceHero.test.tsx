import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { customFetch } from '@/shared/api'
import { AccountBalanceHero } from './AccountBalanceHero'

vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/shared/api', () => ({ customFetch: vi.fn() }))
vi.mock('@/components/charts/area-chart', () => ({
  AreaChart: ({ revealSignature }: { revealSignature: string }) => (
    <div data-testid="balance-chart" data-reveal-signature={revealSignature} />
  ),
}))

function mount() {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <AccountBalanceHero accountId="account-1" currency="HKD" />
    </QueryClientProvider>
  )
}

describe('Account balance hero', () => {
  beforeEach(() => vi.clearAllMocks())

  it('keeps the chart mounted while loading and applying another range', async () => {
    let resolveHistory!: (value: unknown) => void
    const deferredRange = getPeriodDates('3m', 'Asia/Hong_Kong')!
    vi.mocked(customFetch).mockImplementation((url) => {
      const params = new URL(String(url), 'http://localhost').searchParams
      if (params.get('start_date') === deferredRange.start) {
        return new Promise((resolve) => { resolveHistory = resolve })
      }
      return Promise.resolve({ points: [{ date: '2026-10-14', balance: 100 }] }) as never
    })
    mount()
    const chart = await screen.findByTestId('balance-chart')
    await waitFor(() => expect(chart).toBeVisible())
    const initialSignature = chart.getAttribute('data-reveal-signature')
    expect(screen.queryByRole('button', { name: 'Hide balance' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '3M' }))
    await waitFor(() =>
      expect(customFetch).toHaveBeenCalledWith(
        expect.stringMatching(
          /\/accounts\/account-1\/balance-history\?start_date=\d{4}-\d{2}-\d{2}&end_date=\d{4}-\d{2}-\d{2}/
        ),
        {},
        expect.any(AbortSignal)
      )
    )
    expect(screen.getByTestId('balance-chart')).toBe(chart)
    expect(chart.getAttribute('data-reveal-signature')).toBe(initialSignature)
    expect(screen.getByRole('region', { name: 'Balance trend' })).toHaveAttribute(
      'aria-busy',
      'true'
    )
    await act(async () => resolveHistory({ points: [{ date: '2026-10-14', balance: 200 }] }))
    expect(screen.getByTestId('balance-chart')).toBe(chart)
    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'Balance trend' })).toHaveAttribute(
        'aria-busy',
        'false'
      )
    )
    expect(screen.getByTestId('balance-chart')).toBe(chart)
    expect(chart.getAttribute('data-reveal-signature')).not.toBe(initialSignature)
  })

  it.each([
    ['MTD', 'mtd'],
    ['Last month', 'last_month'],
    ['YTD', 'ytd'],
  ] as const)(
    'applies the exact %s date bounds and updates the chart signature',
    async (label, period) => {
      vi.mocked(customFetch).mockImplementation(async (url) => {
        const params = new URL(String(url), 'http://localhost').searchParams
        return {
          points: [
            { date: params.get('start_date'), balance: 100 },
            { date: params.get('end_date'), balance: 200 },
          ],
        } as never
      })
      mount()
      await waitFor(() => expect(screen.getByTestId('balance-chart')).toBeVisible())
      fireEvent.click(screen.getByRole('button', { name: label }))
      const range = getPeriodDates(period, 'Asia/Hong_Kong')!
      await waitFor(() =>
        expect(screen.getByTestId('balance-chart')).toHaveAttribute(
          'data-reveal-signature',
          `account-1:${range.start}:${range.end}`
        )
      )
      expect(customFetch).toHaveBeenCalledWith(
        `/accounts/account-1/balance-history?start_date=${range.start}&end_date=${range.end}`,
        {},
        expect.any(AbortSignal)
      )
    }
  )

  it('does not draw missing history as a zero or bridge it with a line', async () => {
    vi.mocked(customFetch).mockResolvedValue({
      points: [
        { date: '2026-10-13', balance: null },
        { date: '2026-10-14', balance: 100 },
      ],
    })
    mount()
    await screen.findByText('No complete balance history for this period.')
    expect(screen.getByTestId('balance-chart')).not.toBeVisible()
  })
})

it.each([
  [100, 150, '50.00%', 'text-green-ink'],
  [100, 50, '50.00%', 'text-rose-ink'],
  [-100, -50, '50.00%', 'text-green-ink'],
  [100, 100, '0.00%', 'text-muted-foreground'],
  [0, 150, '—', 'text-green-ink'],
])('shows window change for balances %s to %s', async (first, last, percent, tone) => {
  vi.mocked(customFetch).mockResolvedValue({ points: [
    { date: '2026-10-01', balance: first }, { date: '2026-10-14', balance: last },
  ] })
  mount()
  const change = await screen.findByLabelText('Balance change in displayed period')
  expect(change).toHaveTextContent(percent)
  expect(change).toHaveClass(tone)
  expect(change).not.toHaveTextContent('Infinity')
})

it('updates the headline and comparison together when the selected history arrives', async () => {
  const target = getPeriodDates('3m', 'Asia/Hong_Kong')!
  let finish!: (value: unknown) => void
  vi.mocked(customFetch).mockImplementation((url) => {
    const params = new URL(String(url), 'http://localhost').searchParams
    if (params.get('start_date') === target.start) return new Promise(resolve => { finish = resolve })
    return Promise.resolve({ points: [{ date: '2026-10-01', balance: 100 }, { date: '2026-10-14', balance: 150 }] }) as never
  })
  mount()
  const headline = screen.getByLabelText('Balance at period end')
  await waitFor(() => expect(headline).toHaveTextContent('150'))
  const change = screen.getByLabelText('Balance change in displayed period')
  expect(change).toHaveTextContent('50.00%')
  fireEvent.click(screen.getByRole('button', { name: '3M' }))
  expect(headline).toHaveTextContent('150')
  expect(change).toHaveTextContent('50.00%')
  await act(async () => finish({ points: [{ date: target.start, balance: 200 }, { date: target.end, balance: 250 }] }))
  await waitFor(() => expect(headline).toHaveTextContent('250'))
  expect(change).toHaveTextContent('25.00%')
})
