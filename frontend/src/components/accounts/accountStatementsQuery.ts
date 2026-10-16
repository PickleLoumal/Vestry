import { listCreditCardStatementsAccountsAccountIdStatementsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import type { AccountResponse } from '@/shared/api'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'

/** Shared by account details and lazy sidebar previews, including payment invalidation. */
export function accountStatementsQueryOptions(accountId: string) {
  return {
    queryKey: ['accounts', accountId, 'statements'] as const,
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      listCreditCardStatementsAccountsAccountIdStatementsGet(accountId, { signal }),
    staleTime: 30_000,
  }
}

export function currentAccountStatement(
  account: AccountResponse,
  statements: CreditCardStatementResponse[]
) {
  const closingDate = account.credit_card?.current_statement_date
  if (!closingDate) return undefined
  return statements.find(
    (statement) => statement.account_id === account.id && statement.closing_date === closingDate
  )
}
