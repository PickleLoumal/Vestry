export type DraftValue = boolean | string

export type ProposalFieldKind = 'boolean' | 'date' | 'json' | 'number' | 'select' | 'tags' | 'text'

export type ProposalFieldConfig = {
  key: string
  label: string
  kind: ProposalFieldKind
  options?: readonly string[]
}

export type ProposalFieldRow = ProposalFieldConfig & {
  value: string
}
