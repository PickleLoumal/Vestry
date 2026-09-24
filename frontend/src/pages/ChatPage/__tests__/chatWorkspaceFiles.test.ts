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
    const source = proposalSource(42, [{ proposalGroup: group, messageId: 42, canAct: true }])!
    expect(source.proposals[0].proposalGroup).toBe(group)
    const [headers, row] = csvParseRows(proposalCsv([group]))
    expect(row[headers.indexOf('Proposal ID')]).toBe(group.items[0].item_id)
    expect(row[headers.indexOf('Description')]).toBe('Lunch, "with friends"\nSecond line')
    expect(row[headers.indexOf('Amount')]).toBe('12345678901234567890.123456')
    expect(row[headers.indexOf('Source Account')]).toBe('000123')
    expect(source).not.toHaveProperty('contentHref')
  })

  it('retains a stable source id across approvals and rejects unsupported table shapes', () => {
    const group = buildProposalGroup()
    const pending = proposalSource(42, [{ proposalGroup: group, messageId: 42, canAct: true }])!
    const approved = proposalSource(42, [
      {
        proposalGroup: { ...group, version: 8, status: 'approved' },
        messageId: 43,
        canAct: true,
      },
    ])!
    expect(approved.id).toBe(pending.id)
    expect(approved.proposals[0].proposalGroup.status).toBe('approved')
    group.items[0].action_type = 'category_change'
    expect(proposalSource(42, [{ proposalGroup: group, messageId: 42, canAct: true }])).toBeNull()
  })

  it('combines all supported groups in one reply, preserving group order and isolating replies', () => {
    const first = buildProposalGroup()
    const second = structuredClone(first)
    second.group_id = 'second'
    second.items.forEach((item) => {
      item.item_id = `second-${item.item_id}`
    })
    const unsupported = {
      ...first,
      group_id: 'category',
      items: [{ ...first.items[0], action_type: 'category_change' }],
    }
    const proposals = [first, second, unsupported, second].map((proposalGroup) => ({
      proposalGroup,
      messageId: 42,
      canAct: true,
    }))
    const source = proposalSource(42, proposals)!
    expect(source.proposals.map(({ proposalGroup }) => proposalGroup.group_id)).toEqual([
      first.group_id,
      second.group_id,
    ])
    const rows = csvParseRows(
      proposalCsv(source.proposals.map(({ proposalGroup }) => proposalGroup))
    )
    expect(rows.slice(1).map((row) => row[0])).toEqual(
      [...first.items, ...second.items].map((item) => item.item_id)
    )
    expect(proposalSource(43, proposals)!.id).not.toBe(source.id)
  })
})
