export type AccountLiquidityClass =
  | 'cash'
  | 'marketable'
  | 'restricted'
  | 'illiquid'
  | 'unclassified'
export type AccountDebtClass = 'mortgage' | 'other' | 'unclassified'

export const ACCOUNT_LIQUIDITY_CLASS_OPTIONS = [
  { value: 'cash', label: 'Cash and deposits' },
  { value: 'marketable', label: 'Marketable investments' },
  { value: 'restricted', label: 'Restricted funds' },
  { value: 'illiquid', label: 'Illiquid assets' },
  { value: 'unclassified', label: 'Not classified' },
] as const

export const ACCOUNT_DEBT_CLASS_OPTIONS = [
  { value: 'mortgage', label: 'Mortgage' },
  { value: 'other', label: 'Other debt' },
  { value: 'unclassified', label: 'Not classified' },
] as const
