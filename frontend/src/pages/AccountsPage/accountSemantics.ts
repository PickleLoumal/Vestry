export function normalizeOpeningBalanceForAccountType(
  accountType: string,
  enteredAmount: number
): number {
  return accountType === 'liability' || accountType === 'credit_card'
    ? -Math.abs(enteredAmount)
    : enteredAmount
}
