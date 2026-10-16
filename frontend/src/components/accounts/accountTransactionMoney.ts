import type { TransactionResponse } from '@/components/transactions/types'

/** Use the selected leg of an FX transfer, never its reporting-currency total. */
export function accountTransactionMoney(transaction: TransactionResponse, accountId: string) {
  const incoming =
    transaction.type === 'income' ||
    (transaction.type === 'transfer' && transaction.destination_account_id === accountId)
  if (
    transaction.type === 'transfer' &&
    !incoming &&
    transaction.original_amount != null &&
    transaction.original_currency
  ) {
    return {
      amount: transaction.original_amount,
      currency: transaction.original_currency,
      sign: '-',
    }
  }
  return {
    amount: transaction.settled_amount ?? transaction.amount,
    currency: transaction.settled_currency ?? transaction.currency,
    sign: incoming ? '+' : '-',
  }
}
