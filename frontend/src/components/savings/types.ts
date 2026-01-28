export interface PiggyBank {
  id: string
  name: string
  account_id: string
  account_name: string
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

export interface PiggyBankListResponse {
  piggy_banks: PiggyBank[]
  total: number
}

export interface PiggyBankCreateResponse {
  success: boolean
  piggy_bank?: PiggyBank
  message: string
}

export interface PiggyBankCreateRequest {
  name: string
  account_id: string
  target_amount?: number
  current_amount?: number
  start_date?: string
  target_date?: string
  notes?: string
  object_group_title?: string
}

export interface PiggyBankUpdateRequest {
  name?: string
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
