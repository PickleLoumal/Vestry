/**
 * Transaction types for the bookkeeping components.
 * These mirror the backend schemas and will be replaced by Orval-generated types.
 */

export type TransactionType = 'expense' | 'income' | 'transfer'

export interface AccountOption {
  id: string
  name: string
  type: string
  currency_code: string
  current_balance: number
  card_network?: string | null
  card_last4?: string | null
}

export interface CategoryOption {
  id: string
  name: string
  type?: string
  /** Rare: API mirror of `type` if the wire shape uses `category_type`. */
  category_type?: string | null
  parent_id?: string | null
  full_path?: string
  depth?: number
  is_leaf?: boolean
  is_budgetable?: boolean
  notes?: string | null
  /** Lucide React export name (PascalCase), e.g. ShoppingBag */
  icon_key?: string | null
}

export interface TransactionResponse {
  id: string
  type: string
  amount: number
  currency: string
  /** Ledger reporting currency magnitude; use for period/day IN+OUT aggregates */
  amount_base: number
  /** Ledger reporting currency for amount_base. */
  reporting_currency: string
  original_amount?: number | null
  original_currency?: string | null
  settled_amount?: number | null
  settled_currency?: string | null
  executed_fx_rate?: number | null
  fx_fee_amount?: number | null
  fx_fee_currency?: string | null
  fx_rate_source?: string | null
  reference_fx_rate?: number | null
  reference_fx_rate_source?: string | null
  fx_gain_loss_amount?: number | null
  fx_gain_loss_currency?: string | null
  description: string
  date: string // ISO date string
  source_account: string
  source_account_id?: string | null
  destination_account: string
  destination_account_id?: string | null
  category?: string | null
  category_id?: string | null
  category_name?: string | null
  category_path?: string | null
  category_icon_key?: string | null
  tags?: string[]
  exclude_from_budget?: boolean
  exclude_from_ei?: boolean
  /** Journal entry kind; `"reconciliation"` = balance reconcile correction (read-only in UI). */
  entry_kind?: string | null
  /** Source subscription display fields for posted subscription charges. */
  subscription_id?: string | null
  subscription_name?: string | null
  subscription_source_url?: string | null
  subscription_icon_key?: string | null
  subscription_icon_url?: string | null
}

export function isBalanceReconciliationTransaction(
  tx: Pick<TransactionResponse, 'entry_kind'>
): boolean {
  return tx.entry_kind === 'reconciliation'
}

export interface TransactionCreateRequest {
  type: TransactionType
  amount: number
  /** Compatibility settlement currency for same-currency writes */
  currency?: string
  entry_kind?: string | null
  original_amount?: number | null
  original_currency?: string | null
  settled_amount?: number | null
  settled_currency?: string | null
  executed_fx_rate?: number | null
  fx_fee_amount?: number | null
  fx_fee_currency?: string | null
  fx_rate_source?: string | null
  description: string
  date: string // ISO date string YYYY-MM-DD
  source_account_id: string
  destination_account_id?: string | null
  category_id?: string | null
  tags?: string[] | null
  // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
  exclude_from_budget?: boolean
  // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
  exclude_from_ei?: boolean
  notes?: string | null
}

export interface TransactionListResponse {
  transactions: TransactionResponse[]
  total: number
  page: number
  limit: number
}

export interface TransactionSummaryResponse {
  income: number
  expense: number
  balance: number
  entries: number
  currency?: string
}

export interface TransactionCategoryBreakdownItem {
  category: string
  category_id?: string | null
  category_name?: string | null
  category_path?: string | null
  category_icon_key?: string | null
  amount: number
  entries: number
}

export interface TransactionCategoryBreakdownResponse {
  items: TransactionCategoryBreakdownItem[]
  total: number
  currency?: string
}

export interface AccountsForTypeResponse {
  source_accounts: AccountOption[]
  destination_accounts: AccountOption[]
}

export type BookkeepingSuggestionConfidence = 'none' | 'low' | 'medium' | 'high'

export interface BookkeepingSuggestionOption {
  id: string
  name: string
  path?: string | null
  count: number
  score?: number | null
}

export interface BookkeepingSuggestionsResponse {
  confidence: BookkeepingSuggestionConfidence
  top_account_confidence: BookkeepingSuggestionConfidence
  top_category_confidence: BookkeepingSuggestionConfidence
  tag_confidence: BookkeepingSuggestionConfidence
  title_confidence?: BookkeepingSuggestionConfidence
  match_count: number
  match_basis: string
  top_account: BookkeepingSuggestionOption | null
  top_category: BookkeepingSuggestionOption | null
  suggested_tags: string[]
  suggested_title?: string | null
}

/** A single category x month cell (reporting currency). */
export interface CategoryMatrixCell {
  period: string
  income: number
  expense: number
  /** Backend-computed MoM expense change percentage; null when no comparable prior month. */
  // biome-ignore lint/style/useNamingConvention: mirrors backend API wire shape.
  expense_mom_pct?: number | null
}

/** One category row in the Accounts overview matrix (subtree rollup). */
export interface CategoryMatrixRow {
  category_id: string | null
  category_name: string
  category_path: string
  parent_id: string | null
  type: string
  icon_key?: string | null
  depth: number
  monthly: CategoryMatrixCell[]
}

/** Response for GET /quant/category-matrix. */
export interface CategoryMatrixResponse {
  months: string[]
  currency: string
  cash_series: number[]
  net_series: number[]
  /** Trailing-window avg net burn per month, aligned to months[]. */
  burn_series: number[]
  /** Backend-computed total expense MoM percentage; null when no comparable prior month. */
  expense_mom_pct_series?: (number | null)[]
  /** Cash / trailing avg expense (months); null = never depletes. */
  gross_runway_series: (number | null)[]
  /** Cash / trailing avg net burn (months); null = surplus. */
  net_runway_series: (number | null)[]
  /** Cash / average net burn after income offsets expenses; null = surplus. */
  stable_runway_series?: (number | null)[]
  rows: CategoryMatrixRow[]
}

export interface CategoriesListResponse {
  categories: CategoryOption[]
}

export interface TransactionCreateResponse {
  success: boolean
  transaction?: TransactionResponse | null
  message: string
}

export interface TransactionDeleteResponse {
  success: boolean
  message: string
}

export interface TransactionParseResponse {
  type: TransactionType
  amount: number
  description: string
  date: string
  source_account_id: string | null
  /** Set for transfers when the parser resolves the receiving account */
  destination_account_id?: string | null
  category_id?: string | null
  category_name: string | null
  category_path?: string | null
  confidence: number
}
