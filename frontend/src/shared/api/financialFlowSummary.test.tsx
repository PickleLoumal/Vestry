import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type ReactNode, createElement } from 'react'
import { expect, it, vi } from 'vitest'
import { useFinancialFlowSummary } from './financialFlowSummary'

const fetch = vi.hoisted(() => vi.fn())
vi.mock('./fetcher', () => ({ customFetch: fetch }))

it('uses the canonical flow contract, refreshes at the actor day boundary, and cancels a departed read', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => createElement(QueryClientProvider, { client }, children)
  fetch.mockImplementation(() => new Promise(() => {}))
  const { rerender, unmount } = renderHook(
    ({ date }) => useFinancialFlowSummary(12, date),
    { initialProps: { date: '2026-10-20' }, wrapper }
  )
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
  expect(fetch.mock.calls[0][0]).toBe('/financial/flow-summary')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ cash_flow_months: 12 })
  const firstSignal = fetch.mock.calls[0][1].signal as AbortSignal
  expect(firstSignal.aborted).toBe(false)
  act(() => rerender({ date: '2026-10-21' }))
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
  expect(firstSignal.aborted).toBe(true)
  const nextSignal = fetch.mock.calls[1][1].signal as AbortSignal
  expect(client.getQueryCache().getAll().every(query => query.queryKey[0] === 'financial')).toBe(true)
  unmount()
  expect(nextSignal.aborted).toBe(true)
  client.clear()
})
