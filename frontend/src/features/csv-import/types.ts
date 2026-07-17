export type CsvImportStatus =
  | 'uploaded'
  | 'queued'
  | 'parsing'
  | 'analyzing'
  | 'needs_input'
  | 'ready'
  | 'committing'
  | 'committed'
  | 'failed'

export type CsvImportStage =
  | 'upload'
  | 'parse'
  | 'profile'
  | 'analyze'
  | 'resolve'
  | 'validate'
  | 'commit'
  | 'complete'

export interface CsvImportProgress {
  stage: CsvImportStage
  completed: number
  total: number
  percent: number
  message?: string | null
}

export interface CsvImportCounts {
  total: number
  importable: number
  included: number
  excluded: number
  duplicates: number
  exceptions: number
  /** Status-incomplete rows that are not excluded. */
  to_review?: number
  committed?: number
}

export type CsvImportCanonicalField =
  | 'date'
  | 'description'
  | 'amount'
  | 'settled_amount'
  | 'settled_currency'
  | 'executed_fx_rate'
  | 'debit'
  | 'credit'
  | 'currency'
  | 'account'
  | 'category'
  | 'merchant'
  | 'transaction_id'
  | 'balance'

export interface CsvImportFieldMapping {
  canonical_field: CsvImportCanonicalField
  source_columns: string[]
  transformation?: string | null
  confidence?: number | null
}

export interface CsvImportMapping {
  fields: CsvImportFieldMapping[]
  date_format?: string | null
  decimal_separator?: '.' | ',' | null
  amount_direction?: 'signed' | 'debit_credit' | 'inflow_positive' | 'outflow_positive' | null
  default_currency?: string | null
  default_account_id?: string | null
  answers?: Record<string, string>
  requires_historical_fx_input?: boolean
}

export type CsvImportEntityResolution = 'reuse' | 'create' | 'unresolved'

export interface CsvImportEntityMatch {
  source_value: string
  entity_id?: string | null
  entity_name?: string | null
  path?: string[] | null
  resolution: CsvImportEntityResolution
  confidence?: number | null
  proposal_key?: string | null
  entity_type?: string | null
  /** Dominant transaction currency inferred at analysis time (account matches). */
  currency?: string | null
  /** Included CSV rows that resolved to this match (category confirm table). */
  transaction_count?: number | null
}

export interface CsvImportDateRange {
  start: string
  end: string
}

export interface CsvImportQuestion {
  id: string
  prompt: string
  options?: Array<{ value: string; label: string }>
}

export interface CsvImportProposalGroupReference {
  group_id: string
  kind: string
  title: string
  status: string
  item_count: number
}

export interface CsvImportReconciliationAccount {
  account_id: string
  name: string
}

export interface CsvImportEntitySetup {
  accounts_confirmed_at?: string | null
  categories_confirmed_at?: string | null
  category_source?: 'csv' | 'strategy' | null
  strategy_id?: string | null
}

export interface CsvImportSession {
  id: string
  status: CsvImportStatus
  version: number
  ai_enabled: boolean
  ai_used: boolean
  filename: string
  file_size?: number | null
  row_count?: number | null
  date_range?: CsvImportDateRange | null
  currencies?: string[]
  counts: CsvImportCounts
  progress?: CsvImportProgress | null
  mapping?: CsvImportMapping | null
  account_matches?: CsvImportEntityMatch[]
  category_matches?: CsvImportEntityMatch[]
  entity_setup?: CsvImportEntitySetup | null
  questions?: CsvImportQuestion[]
  proposal_groups?: CsvImportProposalGroupReference[]
  proposal_warnings?: string[]
  reconciliation_accounts?: CsvImportReconciliationAccount[]
  allowed_actions?: string[]
  error?: string | null
  created_at: string
  updated_at: string
}

export type CsvImportRowDecision = 'pending' | 'include' | 'exclude'
export type CsvImportDuplicateStatus = 'none' | 'exact' | 'possible'
export type CsvImportConfidenceBand = 'high' | 'medium' | 'low'

export interface CsvImportRowEntity {
  id?: string | null
  name: string
  path?: string[] | null
}

export interface CsvImportRowSemantic {
  layer: number
  status: string
  classification: string
  confidence: number
  reason: string
  related_row_numbers: number[]
  source_account?: string | null
  destination_account?: string | null
}

export interface CsvImportDuplicateMatch {
  transaction_id: string
  kind: string
  confidence: number
  description?: string | null
  date?: string | null
  amount?: number | null
  currency?: string | null
}

export interface CsvImportRow {
  id: string
  row_number: number
  date?: string | null
  description?: string | null
  amount?: number | null
  currency?: string | null
  settled_amount?: number | null
  settled_currency?: string | null
  account?: CsvImportRowEntity | null
  counter_account?: CsvImportRowEntity | null
  category?: CsvImportRowEntity | null
  transaction_type?: string | null
  semantic?: CsvImportRowSemantic | null
  decision: CsvImportRowDecision
  duplicate_status: CsvImportDuplicateStatus
  duplicate_matches?: CsvImportDuplicateMatch[]
  confidence: number
  issues: string[]
  raw?: Record<string, string | null>
}

export interface CsvImportRowsResponse {
  items: CsvImportRow[]
  page: number
  page_size: number
  total: number
  pages: number
}

export type CsvImportRowAttention = 'incomplete'

export interface CsvImportRowFilters {
  page?: number
  page_size?: number
  decision?: CsvImportRowDecision | 'all'
  /** Status-incomplete and not excluded — drives the To review tab. */
  attention?: CsvImportRowAttention
  confidence?: CsvImportConfidenceBand | 'all'
  account_id?: string
  category_id?: string
}

export interface CsvImportMappingUpdate {
  version: number
  mapping: CsvImportMapping
}

export interface CsvImportRowDecisionUpdate {
  row_id: string
  decision: Extract<CsvImportRowDecision, 'include' | 'exclude'>
}

export interface CsvImportRowDecisionsUpdate {
  version: number
  decisions: CsvImportRowDecisionUpdate[]
}

export interface CsvImportRowUpdate {
  version: number
  description: string
}

export interface CsvImportRowCurrencyUpdate {
  version: number
  currency: string
}

export interface CsvImportRowSettlementUpdate {
  version: number
  settled_amount: number
  settled_currency: string
}

export interface CsvImportAssignmentOption {
  id: string
  name: string
  path?: string | null
  type?: string | null
  /** Present when the option is a CSV-proposed entity that does not exist in the ledger yet. */
  proposal_key?: string | null
}

export interface CsvImportRowsAssignmentUpdate {
  version: number
  row_ids: string[]
  field: 'account' | 'category'
  entity_id?: string
  proposal_key?: string
}

export interface CsvImportApproveRequest {
  version: number
  idempotency_key: string
}

export type CsvImportAccountSubtype =
  | 'checking'
  | 'savings'
  | 'cash'
  | 'e_wallet'
  | 'credit_card'
  | 'loan'
  | 'line_of_credit'

export type CsvImportCardNetwork =
  | 'generic'
  | 'visa'
  | 'mastercard'
  | 'amex'
  | 'unionpay'
  | 'jcb'

export interface CsvImportAccountConfirmation {
  source_value: string
  proposal_key?: string | null
  entity_id?: string | null
  name?: string | null
  account_type?: 'asset' | 'liability' | null
  subtype?: CsvImportAccountSubtype | null
  currency?: string | null
  card_network?: CsvImportCardNetwork | null
  card_last4?: string | null
  statement_day?: number | null
  payment_due_day?: number | null
}

export interface CsvImportAccountsConfirmRequest {
  version: number
  accounts: CsvImportAccountConfirmation[]
}

export interface CsvImportCategoryTreeNode {
  name: string
  category_type: 'expense' | 'income'
  entity_id?: string | null
  source_values?: string[]
  children?: CsvImportCategoryTreeNode[]
}

export interface CsvImportCategoriesConfirmRequest {
  version: number
  source: 'csv' | 'strategy'
  strategy_id?: string | null
  tree: CsvImportCategoryTreeNode[]
}

export interface CsvImportCategoryStrategyNode {
  name: string
  category_type: 'expense' | 'income'
  children: CsvImportCategoryStrategyNode[]
}

export interface CsvImportCategoryStrategy {
  id: string
  name: string
  description: string
  tree: CsvImportCategoryStrategyNode[]
}
