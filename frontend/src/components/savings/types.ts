export interface PiggyBankLinkedAccount {
  id: string
  name: string
  /** When true, that account's ledger balance is merged into goal progress. */
  include_ledger_balance?: boolean
}

export interface PiggyBank {
  id: string
  name: string
  account_id: string
  account_name: string
  linked_accounts?: PiggyBankLinkedAccount[]
  currency_code: string
  current_amount: number
  target_amount?: number
  percentage?: number
  left_to_save?: number
  save_per_month?: number
  start_date?: string
  target_date?: string
  notes?: string
  active: boolean
  order: number
  object_group_id?: string
  object_group_title?: string
}

/** Map account id → goal name that already owns that account (optionally skip one goal when editing). */
export function accountIdsReservedByOtherGoals(
  piggyBanks: PiggyBank[],
  excludeGoalId?: string
): Map<string, string> {
  const m = new Map<string, string>()
  for (const pb of piggyBanks) {
    if (excludeGoalId && pb.id === excludeGoalId) continue
    const rows = pb.linked_accounts?.length
      ? pb.linked_accounts
      : pb.account_id
        ? [{ id: pb.account_id, name: pb.account_name }]
        : []
    for (const r of rows) {
      m.set(r.id, pb.name)
    }
  }
  return m
}

export interface PiggyBankListResponse {
  piggy_banks: PiggyBank[]
  total: number
  reporting_currency?: string
  total_current_reporting?: number
  total_target_reporting?: number
  percentage_reporting?: number | null
}

export interface PiggyBankCreateResponse {
  success: boolean
  piggy_bank?: PiggyBank
  message: string
}

export interface PiggyBankCreateRequest {
  name: string
  account_ids: string[]
  account_id?: string
  /** Per linked account: count ledger balance toward progress. */
  include_ledger_balance_by_account_id?: Record<string, boolean>
  target_amount?: number
  current_amount?: number
  start_date?: string
  target_date?: string
  notes?: string
  object_group_title?: string
}

export interface PiggyBankUpdateRequest {
  name?: string
  account_ids?: string[]
  include_ledger_balance_by_account_id?: Record<string, boolean>
  target_amount?: number
  current_amount?: number
  start_date?: string
  target_date?: string
  notes?: string
  active?: boolean
  object_group_title?: string
}

export interface PiggyBankMoneyRequest {
  amount: number
  from_account_id: string
  to_account_id: string
}

// Events (deposit/withdrawal history)
export interface PiggyBankEvent {
  id: string
  amount: number
  currency: string
  date: string
  piggy_bank_id: string
  piggy_bank_name: string
  transaction_journal_id?: string | null
}

export interface PiggyBankEventsResponse {
  events: PiggyBankEvent[]
  total: number
}

/** Accounts whose ledger balance is merged into goal progress (server flag). */
export function piggyLedgerInclusionInitial(pb: PiggyBank): Set<string> {
  const linked = pb.linked_accounts?.length
    ? pb.linked_accounts
    : pb.account_id
      ? [{ id: pb.account_id, name: pb.account_name, include_ledger_balance: undefined as boolean | undefined }]
      : []
  if (linked.length === 0) return new Set()
  if (linked.length === 1) {
    const one = linked[0]
    if (one.include_ledger_balance === true) return new Set([one.id])
    return new Set()
  }
  const s = new Set<string>()
  for (const la of linked) {
    if (la.include_ledger_balance === true) s.add(la.id)
  }
  return s
}

/** Comma-joined funding account names for cards and headers. */
export function piggyFundingAccountsLabel(pb: PiggyBank): string {
  const rows = pb.linked_accounts?.length
    ? pb.linked_accounts
    : pb.account_id
      ? [{ id: pb.account_id, name: pb.account_name }]
      : []
  if (!rows.length) return '—'
  return rows.map((r) => r.name).join(' · ')
}
