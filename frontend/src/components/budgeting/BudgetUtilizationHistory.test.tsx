import { spendingForecast } from '@/test/fixtures/spendingForecast'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { BudgetUtilizationHistory } from './BudgetUtilizationHistory'
const fetchMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
vi.mock('@/shared/api/fetcher', () => ({
  customFetch: fetchMocks.customFetch,
}))
vi.mock('@/hooks/useLocalDateKey', async () => {
  const actual =
    await vi.importActual<typeof import('@/hooks/useLocalDateKey')>('@/hooks/useLocalDateKey')
  return {
    ...actual,
    getLocalDateKey: () => '2026-08-15',
    getLocalMonthKey: () => '2026-08',
    useLocalDateKey: () => '2026-08-15',
  }
})
describe('BudgetUtilizationHistory', () => {
  beforeEach(() => {
    fetchMocks.customFetch.mockReset()
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      width: 800,
      height: 208,
      x: 0,
      y: 0,
      top: 0,
      left: 0,
      right: 800,
      bottom: 208,
      toJSON() {},
    })
    fetchMocks.customFetch.mockResolvedValue(spendingForecast)
  })
  it('uses one normalized history request and keyboard-selectable month bars', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const onSelectMonth = vi.fn()
    render(
      <QueryClientProvider client={queryClient}>
        <BudgetUtilizationHistory selectedMonth="2026-08" onSelectMonth={onSelectMonth} />
      </QueryClientProvider>
    )
    expect(screen.getByText('Spending trend')).toBeInTheDocument()
    expect(
      screen.queryByRole('group', { name: 'Spending trend date range' })
    ).not.toBeInTheDocument()
    expect(await screen.findByText('Feb 2026 – Jan 2027')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: 'Select Jul 2026' })).toHaveLength(2)
    })
    expect(
      fetchMocks.customFetch.mock.calls.filter(([url]) => url.startsWith('/budgets/forecast'))
    ).toHaveLength(1)
    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/budgets/forecast?as_of_date=2026-08-15',
      expect.objectContaining({ signal: expect.any(AbortSignal) })
    )
    expect(
      screen.getByRole('figure', {
        name: 'Monthly spending: previous 6 months, current month and next 5 months',
      })
    ).toBeInTheDocument()
    const julyBars = screen.getAllByRole('button', { name: 'Select Jul 2026' })
    expect(julyBars).toHaveLength(2)
    const julyBar = julyBars[0]
    fireEvent.keyDown(julyBar, { key: 'Enter' })
    expect(onSelectMonth).toHaveBeenCalledWith('2026-07')
    const julyShape = julyBar.querySelector('rect')
    expect(julyShape).toHaveAttribute('fill', 'var(--pace-activity-total)')
    const comparableShape = julyBars[1].querySelector('rect')
    expect(comparableShape?.getAttribute('fill')).toMatch(/^url\(#budget-comparison-/)
    expect(comparableShape).toHaveAttribute('x', julyShape?.getAttribute('x'))
    const fullHeight = Number(julyShape?.getAttribute('height'))
    const comparableHeight = Number(comparableShape?.getAttribute('height'))
    expect(comparableHeight / fullHeight).toBeCloseTo(7000 / 16000, 3)
    expect(Number(comparableShape?.getAttribute('y')) + comparableHeight).toBeCloseTo(
      Number(julyShape?.getAttribute('y')) + fullHeight,
      3
    )
    const figure = screen.getByRole('figure')
    const averageLine = figure.querySelector('[data-spending-average]')
    expect(
      Math.abs(Number(averageLine?.getAttribute('x2')) - Number(averageLine?.getAttribute('x1')))
    ).toBe(800)
    const averageLabel = [...figure.querySelectorAll('text')].find(
      (node) => node.textContent === 'Average'
    )
    expect(Number(averageLabel?.getAttribute('y'))).toBeLessThan(
      Number(averageLine?.getAttribute('y1'))
    )
    const januaryShape = screen
      .getByRole('button', { name: 'Select Jan 2027' })
      .querySelector('rect')
    expect(
      Number(januaryShape?.getAttribute('x')) + Number(januaryShape?.getAttribute('width'))
    ).toBeLessThan(700)
    const currentBars = screen.getAllByRole('button', {
      name: 'Select Aug 2026',
    })
    expect(
      currentBars.some((bar) =>
        bar.querySelector('rect')?.getAttribute('fill')?.startsWith('url(#budget-today-')
      )
    ).toBe(true)
    const januaryBar = screen.getByRole('button', { name: 'Select Jan 2027' })
    expect(januaryBar.querySelector('rect')).toHaveAttribute('fill-opacity', '0.12')
    fireEvent.click(januaryBar)
    expect(onSelectMonth).toHaveBeenLastCalledWith('2027-01')
  })
})
