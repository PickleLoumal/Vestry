/** Grouped transaction proposals from tool output or session history (snake_case, API-aligned). */
export type ProposalRevisionView = {
  revision_id: string
  supersedes_revision_id?: string | null
  summary: string
  details: Record<string, unknown>
  impact_snapshot: Record<string, unknown>
  payload: Record<string, unknown>
  status: string
  created_at?: string
}

export type ProposalItemView = {
  item_id: string
  display_order: number
  action_type: string
  status: string
  execution_result: Record<string, unknown> | null
  legacy_proposal_id?: string | null
  current_revision: ProposalRevisionView
}

export type ProposalGroupView = {
  group_id: string
  kind: string
  status: string
  title: string
  summary: string
  version: number
  created_at?: string
  approved_at?: string | null
  executed_at?: string | null
  expires_at?: string | null
  items: ProposalItemView[]
}
