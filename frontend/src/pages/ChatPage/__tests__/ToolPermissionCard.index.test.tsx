import { describe, expect, it } from 'vitest'

import { ToolPermissionCard } from '../ToolPermissionCard'
import { ToolPermissionCard as ToolPermissionCardIndex } from '../ToolPermissionCard/index'
import type { ProposalGroupView, ProposalItemView, ProposalRevisionView } from '../types'

describe('ToolPermissionCard.index', () => {
  it('keeps extensionless imports compatible with the directory index', () => {
    expect(ToolPermissionCard).toBe(ToolPermissionCardIndex)
  })

  it('keeps proposal view types available through ChatPage/types re-exports', () => {
    const revision: ProposalRevisionView = {
      revision_id: 'rev_1',
      summary: 'Test',
      details: {},
      impact_snapshot: {},
      payload: {},
      status: 'pending',
    }
    const item: ProposalItemView = {
      item_id: 'item_1',
      display_order: 1,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      current_revision: revision,
    }
    const group: ProposalGroupView = {
      group_id: 'grp_1',
      kind: 'transaction_batch',
      status: 'pending',
      title: 'Test',
      summary: 'Test',
      version: 1,
      items: [item],
    }

    expect(group.items[0].current_revision.revision_id).toBe('rev_1')
  })
})
