import type { components } from '@vestry/runtime-contracts/openapi'

type Parsed = components['schemas']['TransactionParseResponse']
type Account = components['schemas']['AccountOption']
type Create = components['schemas']['TransactionCreateRequest']

export interface BookingDraft {
  parsed: Parsed
  accounts: Account[]
  receivedAmount?: string
}

export type BookingReview =
  | { kind: 'source' | 'destination'; draft: BookingDraft; choices: Account[] }
  | { kind: 'settlement'; draft: BookingDraft; currency: string }
  | {
      kind: 'confirm'
      payload: Pick<
        Create,
        | 'type'
        | 'description'
        | 'date'
        | 'source_account_id'
        | 'destination_account_id'
        | 'category_id'
        | 'settled_amount'
        | 'settled_currency'
      > & { amount: string; currency: string }
      source: Account
      destination?: Account
      category?: string | null
    }

export function positiveDecimal(value: string): boolean {
  return /^(?:\d+(?:\.\d+)?|\.\d+)$/.test(value) && /[1-9]/.test(value)
}

export function reviewBooking(draft: BookingDraft): BookingReview {
  const { parsed, accounts } = draft
  if (!positiveDecimal(parsed.amount_decimal))
    throw new Error('The parsed amount must be positive.')
  if (!accounts.length) throw new Error('This ledger has no accounts.')
  const source = accounts.find((account) => account.id === parsed.source_account_id)
  if (!source) return { kind: 'source', draft, choices: accounts }

  const currency = parsed.currency ?? source.currency_code
  let destination: Account | undefined
  let settled: { settled_amount: string; settled_currency: string } | undefined
  if (parsed.type === 'transfer') {
    const choices = accounts.filter((account) => account.id !== source.id)
    if (!choices.length) throw new Error('A transfer requires two distinct accounts.')
    destination = choices.find((account) => account.id === parsed.destination_account_id)
    if (!destination) return { kind: 'destination', draft, choices }
    if (source.currency_code !== destination.currency_code) {
      const received =
        currency === destination.currency_code ? parsed.amount_decimal : draft.receivedAmount
      if (!received) return { kind: 'settlement', draft, currency: destination.currency_code }
      settled = { settled_amount: received, settled_currency: destination.currency_code }
    }
  }

  return {
    kind: 'confirm',
    source,
    destination,
    category: parsed.category_path ?? parsed.category_name,
    payload: {
      type: parsed.type,
      amount: parsed.amount_decimal,
      currency,
      description: parsed.description,
      date: parsed.date,
      source_account_id: source.id,
      destination_account_id: destination?.id ?? null,
      category_id: parsed.category_id ?? null,
      ...settled,
    },
  }
}
