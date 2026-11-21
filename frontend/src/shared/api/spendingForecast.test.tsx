import { spendingForecast } from '@/test/fixtures/spendingForecast'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { useBudgetPlan, useSpendingForecast } from './budgetPlan'
const mocks = vi.hoisted(() => ({
  fetch: vi.fn(),
  date: vi.fn(() => '2026-08-15'),
}))
vi.mock('./fetcher', () => ({ customFetch: mocks.fetch }))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
vi.mock('@/hooks/useLocalDateKey', () => ({ useLocalDateKey: mocks.date }))
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } })
describe('one backend spending forecast', () => {
  it('shares total and category responses, preserves server numbers, and uses the profile date', async () => {
    mocks.fetch.mockResolvedValue(spendingForecast)
    const cache = client()
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={cache}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => [useSpendingForecast(), useSpendingForecast()], { wrapper })
    await waitFor(() => expect(result.current[0].isSuccess).toBe(true))
    expect(mocks.fetch).toHaveBeenCalledTimes(1)
    expect(mocks.fetch).toHaveBeenCalledWith(
      '/budgets/forecast?as_of_date=2026-08-15',
      expect.objectContaining({ signal: expect.any(AbortSignal) })
    )
    expect(mocks.date).toHaveBeenCalledWith('Asia/Hong_Kong')
    expect(result.current[1].data?.series[0].average_spend).toBe(12345.67)
    expect(result.current[1].data?.series[0].points.at(-1)?.forecast_total_spend).toBe(258.25)
  })
  it('keeps account forecasts separate and passes cancellation', async () => {
    mocks.fetch.mockClear()
    mocks.fetch.mockResolvedValue({ ...spendingForecast, account_id: 'card' })
    const cache = client()
    const { result } = renderHook(() => useSpendingForecast('card'), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={cache}>{children}</QueryClientProvider>
      ),
    })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(mocks.fetch).toHaveBeenCalledWith(
      '/budgets/forecast?as_of_date=2026-08-15&account_id=card',
      expect.objectContaining({ signal: expect.any(AbortSignal) })
    )
  })
  it('uses the same profile date for budget execution', async () => {
    mocks.fetch.mockClear()
    mocks.fetch.mockResolvedValue({ availability: 'unavailable' })
    const cache = client()
    const { result } = renderHook(() => useBudgetPlan('2026-08'), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={cache}>{children}</QueryClientProvider>
      ),
    })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(mocks.fetch).toHaveBeenCalledWith(
      '/budgets/plan?month=2026-08&as_of_date=2026-08-15',
      expect.objectContaining({ method: 'GET' })
    )
  })
})
