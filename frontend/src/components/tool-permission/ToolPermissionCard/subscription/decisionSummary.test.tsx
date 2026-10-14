import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { ProposalGroupView } from '../../proposals/types'
import { ProposalGroupCard, ToolPermissionCardLookupDataProvider } from '../controller'
import { TOOL_PERMISSION_LOOKUP_DATA, buildSubscriptionChangeProposalGroup } from '../fixtures'
import { subscriptionDecisionSummary } from './decisionSummary'

function singleGroup(id: string, name: string): ProposalGroupView {
  const group = buildSubscriptionChangeProposalGroup()
  const template = group.items[1]
  return {
    ...group,
    group_id: id,
    title: '1 subscription change ready',
    items: [
      {
        ...template,
        item_id: `${id}-item`,
        current_revision: {
          ...template.current_revision,
          details: {
            current_subscription: {
              name,
              amount: '19.99',
              currency: 'USD',
              active: true,
              account_id: 'visa',
              schedule: { frequency: 'monthly' },
            },
            before: { account_display: 'Old account' },
            after: { account_id: 'visa', account_display: 'Visa Gold', active: true },
          },
          payload: { patch: { account_id: 'visa' } },
        },
      },
    ],
  }
}

describe('subscription decision identity', () => {
  it('summarizes a changed account as Update, with the same name and exact price shown by the card', () => {
    const group = singleGroup('google', 'Google One')
    expect(
      subscriptionDecisionSummary(group.items, [
        {
          id: 'visa',
          name: 'Visa Gold',
          type: 'liability',
          currency_code: 'USD',
          card_last4: '7486',
        },
      ])
    ).toEqual({
      message: 'Update Google One',
      detail: '19.99 USD/month · Visa Gold ···· 7486',
      count: 1,
    })
  })

  it('lists every pending action in a batch and omits already settled items', () => {
    const group = buildSubscriptionChangeProposalGroup()
    group.items[0].status = 'approved'
    const summary = subscriptionDecisionSummary(group.items, [])
    expect(summary).toEqual({
      message: 'Apply 4 subscription changes',
      detail: 'Update Netflix · Pause Spotify · Resume iCloud · Delete Old app',
      count: 4,
    })
    expect(summary.detail).not.toContain('Disney+')
  })

  it('keeps separate docked approvals identifiable and sends decisions to the correct latest group version', async () => {
    const first = singleGroup('adobe', 'Adobe Creative Cloud')
    const second = { ...singleGroup('google', 'Google One'), version: 11 }
    const approve = vi.fn().mockResolvedValue(undefined)
    const reject = vi.fn().mockResolvedValue(undefined)
    const dock = document.createElement('div')
    document.body.appendChild(dock)
    const renderGroups = (google: ProposalGroupView) => (
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter>
          <ToolPermissionCardLookupDataProvider value={TOOL_PERMISSION_LOOKUP_DATA}>
            {[first, google].map((group) => (
              <ProposalGroupCard
                key={group.group_id}
                proposalGroup={group}
                messageId={42}
                canAct
                decisionContainer={dock}
                onApproveProposalGroup={approve}
                onRejectProposalGroup={reject}
              />
            ))}
          </ToolPermissionCardLookupDataProvider>
        </MemoryRouter>
      </QueryClientProvider>
    )
    const view = render(renderGroups(second))
    try {
      const adobe = within(dock).getByRole('group', { name: /Update Adobe Creative Cloud/ })
      const google = within(dock).getByRole('group', { name: /Update Google One/ })
      expect(adobe).toHaveTextContent('19.99 USD/month')
      expect(google).toHaveTextContent('Visa Gold')
      expect(dock).not.toHaveTextContent('1 subscription change ready')
      view.rerender(renderGroups({ ...second, version: 12 }))
      fireEvent.click(within(google).getByRole('button', { name: /^Approve: Update Google One/ }))
      await waitFor(() => expect(approve).toHaveBeenCalledWith(42, 'google', 12))
      expect(approve).toHaveBeenCalledOnce()
      fireEvent.click(
        within(adobe).getByRole('button', { name: /^Reject: Update Adobe Creative Cloud/ })
      )
      await waitFor(() => expect(reject).toHaveBeenCalledWith(42, 'adobe', first.version))
      expect(
        screen.queryByText('Vestry would like to apply this proposal.')
      ).not.toBeInTheDocument()
    } finally {
      view.unmount()
      dock.remove()
    }
  })
})
