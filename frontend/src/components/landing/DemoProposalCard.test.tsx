import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import { getActiveProfileTimezone, setActiveProfileTimezone } from '@/shared/profileTimezone'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DemoProposalCard } from './DemoProposalCard'
import { DEMO_BUDGET_GROUP } from './feature-sections/demo-data/budget'
import {
  DEMO_BOOKING_GROUP,
  DEMO_GOAL_CREATE_GROUP,
  DEMO_INSTALLMENT_GROUP,
  DEMO_SUBSCRIPTION_GROUP,
} from './mockData'

describe('public proposal demos', () => {
  beforeEach(() => setActiveProfileTimezone(null))
  afterEach(() => setActiveProfileTimezone('Asia/Hong_Kong'))

  it.each([
    DEMO_BOOKING_GROUP,
    DEMO_INSTALLMENT_GROUP,
    DEMO_SUBSCRIPTION_GROUP,
    DEMO_GOAL_CREATE_GROUP,
    DEMO_BUDGET_GROUP,
  ])('renders $kind without authentication or live lookups', (proposalGroup) => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const view = render(
      <QueryClientProvider client={client}>
        <DemoProposalCard proposalGroup={proposalGroup} messageId={1} canAct hideActions />
      </QueryClientProvider>
    )
    expect(view.container.textContent?.trim().length).toBeGreaterThan(0)
    expect(
      client
        .getQueryCache()
        .getAll()
        .every((query) => query.state.fetchStatus === 'idle')
    ).toBe(true)
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(() => getActiveProfileTimezone()).toThrow('missing a timezone')
    view.unmount()
    client.clear()
  })

  it('still requires the actor timezone for live cards', () => {
    const client = new QueryClient()
    expect(() =>
      render(
        <QueryClientProvider client={client}>
          <ToolPermissionCard proposalGroup={DEMO_BOOKING_GROUP} messageId={1} canAct />
        </QueryClientProvider>
      )
    ).toThrow('missing a timezone')
    client.clear()
  })
})
