export function normalizeOpeningBalanceForAccountType(
  accountType: string,
  enteredAmount: number
): number {
  return accountType === 'liability' ? -Math.abs(enteredAmount) : enteredAmount
}
