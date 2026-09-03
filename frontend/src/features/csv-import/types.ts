import type {
  AccountReference,
  CategoryReference,
  CsvImportCashFlowSummaryResponse,
  CsvImportRecurringCandidateResponse,
  CsvImportRowDuplicateMatchResponse,
  CsvImportRowIssueResponse,
  CsvImportRowReadinessBlockerResponse,
  CsvImportRowReadinessItemResponse,
  CsvImportRowReadinessResponse,
  CsvImportVersionRequest,
  CsvReviewResolutionItemResponse,
  CsvReviewResolutionItemResponseAction,
  CsvReviewResolutionItemResponseCapabilityId,
  CsvReviewResolutionResultResponse,
  CsvReviewResolutionRunResponse,
  CsvReviewResolutionBatchAcceptRequest as GeneratedCsvReviewResolutionBatchAcceptRequest,
  CsvReviewResolutionBatchAcceptResponse as GeneratedCsvReviewResolutionBatchAcceptResponse,
  CsvReviewResolutionBatchReceiptResponse as GeneratedCsvReviewResolutionBatchReceiptResponse,
  CsvReviewResolutionBatchUnitResponse as GeneratedCsvReviewResolutionBatchUnitResponse,
  CsvReviewResolutionItemAcceptResponse as GeneratedCsvReviewResolutionItemAcceptResponse,
  InstallmentRecurringReviewDetails,
  PendingAccountReference,
  PendingCategoryReference,
  ReviewCsvImportRecurringCandidateImportsSessionIdRecurringCandidateIdPatchBody,
  ReviewScope,
  SubscriptionRecurringReviewDetails,
} from '@/shared/api/generated/model'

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
  /** Included rows that have not been posted to the ledger yet. */
  pending?: number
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
  | 'direction'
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

export type CsvImportCashFlowSummary = CsvImportCashFlowSummaryResponse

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

export type CsvImportRecurringCandidate = CsvImportRecurringCandidateResponse
export type CsvImportRecurringClassification = CsvImportRecurringCandidate['classification']
export type CsvImportRecurringReviewField = CsvImportRecurringCandidate['confirmed_fields'][number]
export type CsvImportRecurringAmountBasis = NonNullable<
  InstallmentRecurringReviewDetails['amount_basis']
>
export type CsvImportRecurringFeeBasis = NonNullable<InstallmentRecurringReviewDetails['fee_basis']>

/** Editable Meta-sidebar draft, derived from the two generated typed detail contracts. */
export type CsvImportRecurringDraftDetails = SubscriptionRecurringReviewDetails &
  InstallmentRecurringReviewDetails

export interface CsvImportReconciliationAccount {
  account_id: string
  name: string
}

export interface CsvImportEntitySetup {
  mapping_confirmed_at?: string | null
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
  cash_flow_summary?: CsvImportCashFlowSummary | null
  counts: CsvImportCounts
  progress?: CsvImportProgress | null
  mapping?: CsvImportMapping | null
  account_matches?: CsvImportEntityMatch[]
  category_matches?: CsvImportEntityMatch[]
  entity_setup?: CsvImportEntitySetup | null
  questions?: CsvImportQuestion[]
  recurring_candidates?: CsvImportRecurringCandidate[]
  proposal_groups?: CsvImportProposalGroupReference[]
  proposal_warnings?: string[]
  reconciliation_accounts?: CsvImportReconciliationAccount[]
  allowed_actions?: string[]
  error?: string | null
  failed_operation?: 'analysis' | 'commit' | null
  created_at: string
  updated_at: string
}

/**
 * Include/exclude is an action, never a review state. Readiness (issues) is
 * the single import gate; there is no third "pending" decision.
 */
export type CsvImportRowDecision = 'include' | 'exclude'
export type CsvImportDuplicateStatus = 'none' | 'exact' | 'possible'
/** User verdict on a duplicate signal; the detection itself is never erased. */
export type CsvImportDuplicateDecision = 'none' | 'not_duplicate' | 'confirmed_duplicate'
export type CsvImportConfidenceBand = 'high' | 'medium' | 'low'

export interface CsvImportRowEntity {
  id?: string | null
  name: string
  path?: string[] | null
  type?: 'expense' | 'income' | null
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

export type CsvImportDuplicateMatch = CsvImportRowDuplicateMatchResponse

/** Structured row issue: `code` drives behaviour, `field` anchors UI controls. */
export type CsvImportRowIssue = CsvImportRowIssueResponse
export type CsvImportRowReadinessBlocker = CsvImportRowReadinessBlockerResponse
export type CsvImportRowReadinessItem = CsvImportRowReadinessItemResponse
/** Server-computed Status checklist and Include gate — the single authority. */
export type CsvImportRowReadiness = Omit<
  CsvImportRowReadinessResponse,
  'blockers' | 'checklist'
> & {
  blockers: CsvImportRowReadinessBlocker[]
  checklist: CsvImportRowReadinessItem[]
}

export type CsvReviewResolutionRunStatus = 'queued' | 'working' | 'ready' | 'failed'
export type CsvReviewResolutionRowStatus =
  | CsvReviewResolutionRunStatus
  | 'unprocessed'
  | 'needs_user'
  | 'accepted'
  | 'stale'
export type CsvReviewAccountRef = AccountReference | PendingAccountReference
export type CsvReviewCategoryRef = CategoryReference | PendingCategoryReference
export type CsvReviewResolutionAction = Exclude<CsvReviewResolutionItemResponseAction, null>
export type CsvReviewResolutionScope = ReviewScope

export type CsvReviewCapabilityId = CsvReviewResolutionItemResponseCapabilityId

export type CsvReviewResolutionItem = Omit<CsvReviewResolutionItemResponse, 'capability_id'> & {
  capability_id: CsvReviewCapabilityId
}

export type CsvReviewResolutionRun = Omit<CsvReviewResolutionRunResponse, 'items'> & {
  items: CsvReviewResolutionItem[]
}

export type CsvReviewResolutionResultEvent = Omit<
  CsvReviewResolutionResultResponse,
  'items' | 'row_statuses'
> & {
  row_statuses: Record<string, CsvReviewResolutionRowStatus>
  items: CsvReviewResolutionItem[]
}

export type CsvReviewResolutionItemAcceptResponse = Omit<
  GeneratedCsvReviewResolutionItemAcceptResponse,
  'session' | 'result'
> & {
  session: CsvImportSession
  result: CsvReviewResolutionResultEvent
}

export type CsvReviewResolutionItemAcceptRequest = CsvImportVersionRequest

export type CsvReviewResolutionBatchAcceptRequest = GeneratedCsvReviewResolutionBatchAcceptRequest

export type CsvReviewResolutionBatchUnit = Omit<
  GeneratedCsvReviewResolutionBatchUnitResponse,
  'result'
> & {
  result: CsvReviewResolutionResultEvent | null
}

export type CsvReviewResolutionBatchReceipt = Omit<
  GeneratedCsvReviewResolutionBatchReceiptResponse,
  'units'
> & {
  units: CsvReviewResolutionBatchUnit[]
}

export type CsvReviewResolutionBatchAcceptResponse = Omit<
  GeneratedCsvReviewResolutionBatchAcceptResponse,
  'session' | 'receipt'
> & {
  session: CsvImportSession
  receipt: CsvReviewResolutionBatchReceipt
}

export interface CsvImportRow {
  id: string
  row_number: number
  date?: string | null
  description?: string | null
  amount?: string | null
  currency?: string | null
  settled_amount?: string | null
  settled_currency?: string | null
  account?: CsvImportRowEntity | null
  counter_account?: CsvImportRowEntity | null
  category?: CsvImportRowEntity | null
  transaction_type?: string | null
  semantic?: CsvImportRowSemantic | null
  recurring?: CsvImportRecurringCandidate | null
  decision: CsvImportRowDecision
  duplicate_status: CsvImportDuplicateStatus
  duplicate_decision?: CsvImportDuplicateDecision
  duplicate_matches?: CsvImportDuplicateMatch[]
  confidence: number
  issues: string[]
  issue_details?: CsvImportRowIssue[]
  readiness?: CsvImportRowReadiness
  ai_resolution_status?: CsvReviewResolutionRowStatus | null
  suggestions?: CsvReviewResolutionItem[]
  raw?: Record<string, string | null>
}

export interface CsvImportRowsResponse {
  items: CsvImportRow[]
  page: number
  page_size: number
  total: number
  pages: number
  transaction_type_counts?: Partial<Record<CsvImportRowTransactionType, number>>
  recurring_count?: number
  resolution_status_counts?: Partial<Record<CsvImportResolutionFilter, number>>
}

export type CsvImportRowAttention = 'incomplete'
export type CsvImportResolutionFilter =
  | 'unprocessed'
  | 'resolved'
  | 'applied'
  | 'needs_user'
  | 'failed'

export interface CsvImportRowFilters {
  page?: number
  page_size?: number
  decision?: CsvImportRowDecision | 'all'
  /** Status-incomplete and not excluded — drives the To review tab. */
  attention?: CsvImportRowAttention
  /** Latest terminal state from the row's single streamed resolution run. */
  resolution_status?: CsvImportResolutionFilter
  /** Included rows whose ledger transaction has not been created yet. */
  pending_only?: boolean
  /** Rows participating in a detected recurring series. */
  recurring_only?: boolean
  transaction_type?: CsvImportRowTransactionType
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
  decision: CsvImportRowDecision
}

export interface CsvImportRowDecisionsUpdate {
  version: number
  decisions: CsvImportRowDecisionUpdate[]
}

export type CsvImportRowTransactionType = 'expense' | 'income' | 'transfer'

export interface CsvImportRowUpdate {
  version: number
  description?: string
  transaction_type?: CsvImportRowTransactionType
}

export interface CsvImportRowDuplicateDecisionUpdate {
  version: number
  row_ids: string[]
  decision: Exclude<CsvImportDuplicateDecision, 'none'>
  /** When set, only this Related match is decided; omit for bulk/all-matches. */
  match_transaction_id?: string | null
}

export interface CsvImportRowCurrencyUpdate {
  version: number
  currency: string
}

export interface CsvImportRowSettlementUpdate {
  version: number
  settled_amount: string
  settled_currency: string
}

/** Ledger account identity for rendering the system account pill (logo +
 * last4) and the transaction-add style account picker rows. */
export interface CsvImportLedgerAccount {
  id: string
  name: string
  card_last4?: string | null
  card_network?: string | null
  currency_code?: string | null
  current_balance?: number | null
}

export interface CsvImportAssignmentOption {
  id: string
  name: string
  path?: string | null
  type?: string | null
  /** Present when the option is a CSV-proposed entity that does not exist in the ledger yet. */
  proposal_key?: string | null
}

export type CsvImportAssignmentField = 'account' | 'counter_account' | 'category'

export interface CsvImportRowsAssignmentUpdate {
  version: number
  row_ids: string[]
  field: CsvImportAssignmentField
  entity_id?: string
  proposal_key?: string
}

export interface CsvImportApproveRequest {
  version: number
  idempotency_key: string
}

export type CsvImportRecurringReviewRequest =
  ReviewCsvImportRecurringCandidateImportsSessionIdRecurringCandidateIdPatchBody

export type CsvImportCardNetwork = 'generic' | 'visa' | 'mastercard' | 'amex' | 'unionpay' | 'jcb'

export interface CsvImportAccountConfirmation {
  source_value: string
  proposal_key?: string | null
  /** Assignments sharing a merge key resolve to one ledger account. */
  merge_key?: string | null
  entity_id?: string | null
  name?: string | null
  account_type?: 'asset' | 'liability' | 'credit_card' | null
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
