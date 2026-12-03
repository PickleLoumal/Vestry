/** Opt-in HTTP + PostgreSQL + provider + WebSocket + actual component timing.
 * Uses the explicitly configured runtime and owner. This measures DOM updates in
 * jsdom, including queue/provider/publication; it does not measure Electron paint.
 */
import { writeFileSync } from 'node:fs'
import WebSocket from 'ws'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    status: 'authed',
    me: {
      authenticated: true,
      id: process.env.VESTRY_LIVE_INSIGHT_USER,
    },
  }),
}))
vi.mock('@/hooks/useProfileTimezone', () => ({ useProfileTimezone: () => 'Asia/Hong_Kong' }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => process.env.VESTRY_LIVE_INSIGHT_URL,
  isLocalAppMode: () => true,
}))
vi.mock('@/shared/api/websocket', () => ({
  VESTRY_WS_SUBPROTOCOL: 'vestry.v2',
  apiWebSocketUrl: (path: string) =>
    `${process.env.VESTRY_LIVE_INSIGHT_URL?.replace('http', 'ws')}${path}`,
}))

import { BudgetInsight } from '@/components/budgeting/BudgetInsight'
import { AppUpdatesBridge } from '@/features/updates/AppUpdatesBridge'
import { useOverviewInsights } from '@/features/automations/insights'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { WeeklySummary } from './WeeklySummary'

function InsightsUnderTest() {
  const today = useLocalDateKey('Asia/Hong_Kong')
  const plan = useBudgetPlan(today.slice(0, 7), { asOfDate: today })
  const insights = useOverviewInsights()
  return (
    <>
      <AppUpdatesBridge />
      {plan.data?.availability === 'available' && <BudgetInsight plan={plan.data} />}
      <WeeklySummary />
      <output data-testid="ready-status">
        {JSON.stringify({
          budget: insights.data?.budget.items[0]?.status,
          budgetRun: insights.data?.budget.items[0]?.run_id,
          dailyRun: insights.data?.daily_transactions.items[0]?.run_id,
          weekly: insights.data?.daily_transactions.items.map((item) => item.status),
        })}
      </output>
    </>
  )
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it.runIf(process.env.VESTRY_LIVE_INSIGHT_TEST === '1')(
  'renders budget and all seven daily summaries within 3 seconds of mounting',
  async () => {
    const base = process.env.VESTRY_LIVE_INSIGHT_URL!
    const cookie = process.env.VESTRY_LIVE_INSIGHT_COOKIE!
    const realFetch = globalThis.fetch
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers)
      headers.set('Cookie', cookie)
      headers.set('x-vestry-user', '1')
      return realFetch(input, { ...init, headers })
    })
    class AuthenticatedSocket extends WebSocket {
      constructor(url: string, protocols: string[]) {
        super(url, protocols, { headers: { Cookie: cookie, Origin: 'http://localhost:5173' } })
      }
    }
    vi.stubGlobal('WebSocket', AuthenticatedSocket)
    const measurements: Array<Record<string, number | string>> = []
    for (const mode of ['cached', ...Array(6).fill('refresh'), 'cached']) {
      const before = await (await fetch(`${base}/automations/insights`)).json()
      const start = performance.now()
      if (mode === 'refresh') {
        await Promise.all(
          [before.budget, before.daily_transactions].map(async (feed) => {
            const response = await fetch(`${base}/automations/${feed.automation_id}/run-now`, {
              method: 'POST',
            })
            expect(response.status).toBe(202)
          })
        )
      }
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      const view = render(
        <QueryClientProvider client={client}>
          <InsightsUnderTest />
        </QueryClientProvider>
      )
      let budgetMs = 0
      let weeklyMs = 0
      await waitFor(
        () => {
          const state = JSON.parse(view.getByTestId('ready-status').textContent!)
          const budgetFresh =
            mode === 'cached' ||
            (state.budget === 'ready' && state.budgetRun !== before.budget.items[0].run_id)
          const weeklyFresh =
            mode === 'cached' ||
            (state.weekly?.every((status: string) => status === 'ready') &&
              state.dailyRun !== before.daily_transactions.items[0].run_id)
          if (
            !budgetMs &&
            budgetFresh &&
            view.container.querySelector('[data-budget-insight-body] p')?.textContent
          ) {
            budgetMs = performance.now() - start
          }
          const rows = view.container.querySelectorAll('article')
          if (
            !weeklyMs &&
            weeklyFresh &&
            rows.length === 7 &&
            [...rows].every(
              (row) =>
                row.querySelector('button .font-medium')?.textContent &&
                row.querySelector('p')?.textContent
            )
          )
            weeklyMs = performance.now() - start
          expect(budgetMs).toBeGreaterThan(0)
          expect(weeklyMs).toBeGreaterThan(0)
          expect(state.budget).toBe('ready')
          expect(state.weekly).toEqual(Array(7).fill('ready'))
        },
        { timeout: 30000, interval: 10 }
      )
      measurements.push({ mode, budget_ms: Math.round(budgetMs), weekly_ms: Math.round(weeklyMs) })
      console.log('INSIGHT_MOUNT_LATENCY', measurements.at(-1))
      view.unmount()
      client.clear()
      await act(async () => new Promise((resolve) => setTimeout(resolve, 100)))
    }
    writeFileSync(
      '../artifacts/insight-latency-20261022/main-react-http-ws.json',
      JSON.stringify(measurements, null, 2)
    )
    expect(
      measurements.every((row) => Number(row.budget_ms) < 3000 && Number(row.weekly_ms) < 3000)
    ).toBe(true)
  },
  120000
)
