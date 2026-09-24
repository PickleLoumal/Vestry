import { csvParseRows } from 'd3-dsv'
import { describe, expect, it } from 'vitest'
import { proposalCsv, proposalSource } from '../chatWorkspaceFiles'
import { buildProposalGroup } from './ToolPermissionCard.testSupport'

describe('proposal CSV sources', () => {
  it('preserves row identity, decimal strings and escaped content without copying mutable drafts', () => {
    const group = buildProposalGroup()
    group.items[0].current_revision.payload = {
      description: 'Lunch, "with friends"\nSecond line',
      amount: '12345678901234567890.123456',
      source_account_id: '000123',
    }
    const source = proposalSource({ proposalGroup: group, messageId: 42, canAct: true })!
    expect(source.proposal.proposalGroup).toBe(group)
    const [headers, row] = csvParseRows(proposalCsv(group))
    expect(row[headers.indexOf('Proposal ID')]).toBe(group.items[0].item_id)
    expect(row[headers.indexOf('Description')]).toBe('Lunch, "with friends"\nSecond line')
    expect(row[headers.indexOf('Amount')]).toBe('12345678901234567890.123456')
    expect(row[headers.indexOf('Source Account')]).toBe('000123')
    expect(source).not.toHaveProperty('contentHref')
  })

  it('retains a stable source id across approvals and rejects unsupported table shapes', () => {
    const group = buildProposalGroup()
    const pending = proposalSource({ proposalGroup: group, messageId: 42, canAct: true })!
    const approved = proposalSource({
      proposalGroup: { ...group, version: 8, status: 'approved' },
      messageId: 43,
      canAct: true,
    })!
    expect(approved.id).toBe(pending.id)
    expect(approved.proposal.proposalGroup.status).toBe('approved')
    group.items[0].action_type = 'category_change'
    expect(proposalSource({ proposalGroup: group, messageId: 42, canAct: true })).toBeNull()
  })
})
