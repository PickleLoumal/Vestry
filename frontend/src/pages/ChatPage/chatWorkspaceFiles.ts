import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { proposalRowValues, proposalSheets } from '@/components/ledger-spreadsheet/model'
import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import { csvFormatRows } from 'd3-dsv'

export type ProposalSource = Pick<
  ChatFileAttachment,
  'id' | 'name' | 'mediaType' | 'relativePath'
> & {
  proposal: ProposalCardProps
}
export type ChatWorkspaceFile = ChatFileAttachment | ProposalSource

export function proposalSource(proposal: ProposalCardProps): ProposalSource | null {
  const group = proposal.proposalGroup
  const sheets = proposalSheets(group)
  if (
    !sheets.length ||
    sheets.reduce((count, sheet) => count + sheet.items.length, 0) !== group.items.length
  )
    return null
  const name = `${group.title || 'Ledger draft'}.csv`
  return {
    id: `proposal:${group.group_id}`,
    name,
    mediaType: 'text/csv',
    relativePath: `proposals/${group.group_id}/${name}`,
    proposal,
  }
}

/** CSV is derived from the persisted proposal, never a second mutable ledger draft. */
export function proposalCsv(source: ProposalCardProps['proposalGroup']): string {
  const sheets = proposalSheets(source)
  const fields = [
    ...new Map(
      sheets.flatMap((sheet) => sheet.fields.map((field) => [field.key, field] as const))
    ).values(),
  ]
  const value = (entry: unknown): string =>
    entry == null ? '' : typeof entry === 'object' ? JSON.stringify(entry) : String(entry)
  return csvFormatRows([
    ['Proposal ID', 'Action', ...fields.map((field) => field.label)],
    ...sheets.flatMap((sheet) =>
      sheet.items.map((item) => [
        item.item_id,
        item.action_type,
        ...fields.map((field) => value(proposalRowValues(item)[field.key])),
      ])
    ),
  ])
}
