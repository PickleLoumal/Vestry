import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { proposalRowValues, proposalSheets } from '@/components/ledger-spreadsheet/model'
import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import { csvFormatRows } from 'd3-dsv'

export type ProposalSource = Pick<
  ChatFileAttachment,
  'id' | 'name' | 'mediaType' | 'relativePath'
> & {
  proposals: ProposalCardProps[]
}
export type ChatWorkspaceFile = ChatFileAttachment | ProposalSource
const spreadsheetEligibility = new WeakMap<ProposalCardProps['proposalGroup'], boolean>()

export function proposalSource(
  messageId: number,
  candidates: ProposalCardProps[]
): ProposalSource | null {
  const proposals = [
    ...new Map(candidates.map((proposal) => [proposal.proposalGroup.group_id, proposal])).values(),
  ].filter(({ proposalGroup: group }) => {
    const cached = spreadsheetEligibility.get(group)
    if (cached !== undefined) return cached
    const sheets = proposalSheets([group])
    const eligible = (
      sheets.length > 0 &&
      sheets.reduce((count, sheet) => count + sheet.items.length, 0) === group.items.length
    )
    spreadsheetEligibility.set(group, eligible)
    return eligible
  })
  if (!proposals.length) return null
  const titles = new Set(proposals.map(({ proposalGroup }) => proposalGroup.title))
  const name = `${titles.size === 1 ? proposals[0].proposalGroup.title || 'Ledger draft' : 'Ledger proposals'}.csv`
  return {
    id: `reply:${messageId}`,
    name,
    mediaType: 'text/csv',
    relativePath: `replies/${messageId}/${name}`,
    proposals,
  }
}

/** CSV is derived from the persisted proposal, never a second mutable ledger draft. */
export function proposalCsv(groups: ProposalCardProps['proposalGroup'][]): string {
  const sheets = proposalSheets(groups)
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
      sheet.items.map((item) => {
        const values = proposalRowValues(item)
        return [item.item_id, item.action_type, ...fields.map((field) => value(values[field.key]))]
      })
    ),
  ])
}
