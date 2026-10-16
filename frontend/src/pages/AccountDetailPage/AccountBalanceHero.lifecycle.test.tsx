import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterAll, beforeAll, expect, it, vi } from 'vitest'
import { customFetch } from '@/shared/api'
import { AccountBalanceHero } from './AccountBalanceHero'

const phases = vi.hoisted(() => [] as { signature: string | undefined; epoch: number; phase: string }[])
vi.mock('@/components/charts/use-chart-phase-orchestrator', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/components/charts/use-chart-phase-orchestrator')>()
  return { ...actual, useChartPhaseOrchestrator: (options: Parameters<typeof actual.useChartPhaseOrchestrator>[0]) => {
    const state = actual.useChartPhaseOrchestrator(options)
    phases.push({ signature: options.revealSignature, epoch: state.revealEpoch, phase: state.chartPhase })
    return state
  } }
})

vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/shared/api', () => ({ customFetch: vi.fn() }))
// jsdom has no layout; the chart, SVG paths, Motion and Query remain real.
vi.mock('@visx/responsive', () => ({ ParentSize: ({ children }: { children: (size: {width: number; height: number}) => React.ReactNode }) => children({ width: 800, height: 340 }) }))

// jsdom also omits SVG path geometry; path identity is the assertion here.
beforeAll(() => Object.defineProperty(SVGElement.prototype, 'getTotalLength', { configurable: true, value: () => 1000 }))
afterAll(() => Reflect.deleteProperty(SVGElement.prototype, 'getTotalLength'))

it('preserves the real SVG and area across range queries and view switches', async () => {
  vi.mocked(customFetch).mockImplementation(async (url) => {
    const params = new URL(String(url), 'http://localhost').searchParams
    return { points: [{ date: params.get('start_date'), balance: 100 }, { date: params.get('end_date'), balance: 200 }] } as never
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const tree = (view: 'overview' | 'history') => <QueryClientProvider client={client}><AccountBalanceHero accountId="a" currency="HKD" view={view} /></QueryClientProvider>
  const view = render(tree('overview'))
  const region = screen.getByRole('region', { name: 'Balance trend' })
  await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
  const svg = region.querySelector('svg')
  const area = region.querySelector('.visx-area-closed')
  expect(svg).not.toBeNull()
  expect(area).not.toBeNull()
  for (const name of ['MTD', 'Last month', 'YTD', '30d']) {
    fireEvent.click(screen.getByRole('button', { name }))
    await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
    expect(region.querySelector('svg')).toBe(svg)
    expect(region.querySelector('.visx-area-closed')).toBe(area)
  }
  view.rerender(tree('history'))
  view.rerender(tree('overview'))
  expect(region.querySelector('svg')).toBe(svg)
  expect(region.querySelector('.visx-area-closed')).toBe(area)
})

it('keeps the displayed series during slow requests, ignores late ranges and reuses prefetched data', async () => {
  const { getPeriodDates } = await import('@/components/transactions/periodRange')
  const bounds = (period: Parameters<typeof getPeriodDates>[0]) => getPeriodDates(period, 'Asia/Hong_Kong')!
  const signature = (period: Parameters<typeof getPeriodDates>[0]) => bounds(period).start
  const pending = new Map<string, (data: unknown) => void>()
  const result = (start: string, end: string, balance: number) => ({ points: [{ date: start, balance }, { date: end, balance: balance + 100 }] })
  vi.mocked(customFetch).mockReset().mockImplementation((url) => {
    const params = new URL(String(url), 'http://localhost').searchParams
    const start = params.get('start_date')!
    const end = params.get('end_date')!
    if (start === signature('30d')) return Promise.resolve(result(start, end, 100)) as never
    return new Promise(resolve => pending.set(start, resolve))
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(<QueryClientProvider client={client}><AccountBalanceHero accountId="slow" currency="HKD" /></QueryClientProvider>)
  const region = screen.getByRole('region', { name: 'Balance trend' })
  await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
  const svg = region.querySelector('svg')!
  const area = region.querySelector('.visx-area-closed')!
  const oldPath = area.getAttribute('d')
  const initialEpoch = phases.at(-1)!.epoch
  await waitFor(() => expect(pending.has(signature('mtd'))).toBe(true))
  fireEvent.click(screen.getByRole('button', { name: 'MTD' }))
  expect(area.getAttribute('d')).toBe(oldPath)
  expect(phases.at(-1)!.epoch).toBe(initialEpoch)
  expect(screen.queryByText(/Updating balance history/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'YTD' }))
  await waitFor(() => expect(pending.has(signature('ytd'))).toBe(true))
  const { act } = await import('@testing-library/react')
  await act(async () => pending.get(signature('ytd'))!(result(bounds('ytd').start, bounds('ytd').end, 2000)))
  await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
  const currentPath = area.getAttribute('d')
  expect(currentPath).not.toBe(oldPath)
  expect(phases.at(-1)!.epoch).toBe(initialEpoch + 1)
  await act(async () => pending.get(signature('mtd'))!(result(bounds('mtd').start, bounds('mtd').end, 500)))
  expect(area.getAttribute('d')).toBe(currentPath)
  expect(phases.at(-1)!.epoch).toBe(initialEpoch + 1)
  expect(region.querySelector('svg')).toBe(svg)
  expect(region.querySelector('.visx-area-closed')).toBe(area)
  await waitFor(() => expect(pending.has(signature('last_month'))).toBe(true))
  await act(async () => pending.get(signature('last_month'))!(result(bounds('last_month').start, bounds('last_month').end, 700)))
  const calls = vi.mocked(customFetch).mock.calls.length
  fireEvent.click(screen.getByRole('button', { name: 'Last month' }))
  expect(region).toHaveAttribute('aria-busy', 'false')
  expect(vi.mocked(customFetch).mock.calls.length).toBe(calls)
  expect(phases.at(-1)!.epoch).toBe(initialEpoch + 2)
  expect(region.querySelector('.visx-area-closed')).toBe(area)
  view.unmount()
  client.clear()
})

it('does not hide usable history when a background refresh fails', async () => {
  vi.mocked(customFetch).mockReset().mockImplementation(async (url) => {
    const params = new URL(String(url), 'http://localhost').searchParams
    return { points: [{ date: params.get('start_date'), balance: 100 }, { date: params.get('end_date'), balance: 200 }] } as never
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(<QueryClientProvider client={client}><AccountBalanceHero accountId="refresh" currency="HKD" /></QueryClientProvider>)
  const region = screen.getByRole('region', { name: 'Balance trend' })
  await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
  const svg = region.querySelector('svg')!
  const area = region.querySelector('.visx-area-closed')!
  const path = area.getAttribute('d')
  vi.mocked(customFetch).mockRejectedValue(new Error('offline'))
  const { act } = await import('@testing-library/react')
  await act(async () => { await client.refetchQueries({ queryKey: ['accounts', 'refresh', 'balance-history'], type: 'active' }) })
  await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
  expect(svg).toBeVisible()
  expect(region.querySelector('svg')).toBe(svg)
  expect(area.getAttribute('d')).toBe(path)
  expect(screen.queryByText('Balance history is unavailable.')).toBeNull()
  view.unmount()
  client.clear()
})

it('restores the balance after changing a cached range while Overview is hidden', async () => {
  const { getPeriodDates } = await import('@/components/transactions/periodRange')
  const target = getPeriodDates('3m', 'Asia/Hong_Kong')!
  vi.mocked(customFetch).mockReset().mockImplementation(async (url) => {
    const params = new URL(String(url), 'http://localhost').searchParams
    return {
      points: [
        { date: params.get('start_date'), balance: params.get('start_date') === target.start ? 200 : 100 },
        // The balance stays unchanged, while its grouped comparison changes.
        { date: params.get('end_date'), balance: 250 },
      ],
    } as never
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const tree = (view: 'overview' | 'history') => (
    <QueryClientProvider client={client}>
      <AccountBalanceHero accountId="hidden-range" currency="HKD" view={view} />
    </QueryClientProvider>
  )
  const view = render(tree('overview'))
  const region = screen.getByRole('region', { name: 'Balance trend' })
  await waitFor(() => expect(screen.getByLabelText('Balance at period end')).toHaveTextContent('250'))
  const svg = region.querySelector('svg')
  const flow = screen.getByLabelText('Balance at period end').querySelector('number-flow-react')!
  expect(flow).not.toBeNull()
  await waitFor(() => expect(client.getQueryData([
    'accounts', 'hidden-range', 'balance-history', target.start, target.end,
  ])).toBeDefined())

  view.rerender(tree('history'))
  fireEvent.click(screen.getByRole('button', { name: '3M' }))
  // NumberFlowGroup must not measure a retained, unchanged headline under
  // display:none when another member (the period change) receives new data.
  expect(flow.isConnected).toBe(false)
  view.rerender(tree('overview'))

  const headline = screen.getByLabelText('Balance at period end')
  await waitFor(() => expect(headline).toHaveTextContent('250'))
  expect(headline).toBeVisible()
  expect(headline.querySelector('number-flow-react')).not.toBe(flow)
  expect(screen.getByLabelText('Balance change in displayed period')).toHaveTextContent('25.00%')
  expect(region.querySelector('svg')).toBe(svg)
  expect(screen.getByRole('button', { name: '3M' })).toHaveAttribute('aria-pressed', 'true')
  view.unmount()
  client.clear()
})

it('fills the plot width when YTD history starts after January 1', async () => {
  vi.mocked(customFetch).mockReset().mockResolvedValue({
    covered_from: '2026-02-13',
    points: [{ date: '2026-02-13', balance: 100 }, { date: '2026-10-14', balance: 200 }],
  } as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(<QueryClientProvider client={client}><AccountBalanceHero accountId="coverage" currency="HKD" /></QueryClientProvider>)
  const region = screen.getByRole('region', { name: 'Balance trend' })
  await waitFor(() => expect(region).toHaveAttribute('aria-busy', 'false'))
  fireEvent.click(screen.getByRole('button', { name: 'YTD' }))
  await waitFor(() => expect(phases.at(-1)?.signature).toMatch(/coverage:.*-01-01:/))
  const path = region.querySelector('.visx-area-closed')?.getAttribute('d') ?? ''
  // ParentSize = 800; the hero reserves 16 px at either side.
  expect(path).toMatch(/^M0,/)
  expect(path).toContain('768,')
  view.unmount()
  client.clear()
})
