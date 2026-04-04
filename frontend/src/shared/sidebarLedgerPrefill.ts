import type { TransactionParseResponse } from '@/components/transactions/types'

/** React Router location.state key for AI parse prefill from the app sidebar */
export const SIDEBAR_LEDGER_PREFILL_STATE_KEY = 'sidebarLedgerPrefill' as const

export type SidebarLedgerPrefillLocationState = Partial<
  Record<typeof SIDEBAR_LEDGER_PREFILL_STATE_KEY, TransactionParseResponse>
>
