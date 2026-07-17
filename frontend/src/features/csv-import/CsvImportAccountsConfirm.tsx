import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import { CheckmarkCircle02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'
import type {
  CsvImportAccountConfirmation,
  CsvImportCardNetwork,
  CsvImportEntityMatch,
  CsvImportSession,
} from './types'

const CURRENCY_CODES = currencyCodes as string[]

const CARD_NETWORK_OPTIONS: Array<{ value: CsvImportCardNetwork; label: string }> = [
  { value: 'generic', label: 'Generic' },
  { value: 'visa', label: 'Visa' },
  { value: 'mastercard', label: 'Mastercard' },
  { value: 'amex', label: 'Amex' },
  { value: 'unionpay', label: 'UnionPay' },
  { value: 'jcb', label: 'JCB' },
]

interface AccountDraft {
  sourceValue: string
  proposalKey: string | null
  /** Existing ledger account this source maps to; when set the card is read-only. */
  linkedEntityId: string | null
  linkedEntityName: string | null
  name: string
  kind: 'asset' | 'credit'
  currency: string
  cardNetwork: CsvImportCardNetwork
  cardLast4: string
  statementDay: string
  paymentDueDay: string
}

function draftFromMatch(match: CsvImportEntityMatch, fallbackCurrency: string): AccountDraft {
  const linked = match.resolution === 'reuse' && Boolean(match.entity_id)
  return {
    sourceValue: match.source_value,
    proposalKey: match.proposal_key ?? null,
    linkedEntityId: linked ? (match.entity_id ?? null) : null,
    linkedEntityName: linked ? (match.entity_name ?? match.source_value) : null,
    name: match.entity_name?.trim() || match.source_value,
    kind: match.entity_type === 'liability' ? 'credit' : 'asset',
    // Prefer the per-account dominant currency inferred during analysis.
    currency: match.currency?.toUpperCase() || fallbackCurrency,
    cardNetwork: 'generic',
    cardLast4: '',
    statementDay: '',
    paymentDueDay: '',
  }
}

function buildDrafts(session: CsvImportSession): AccountDraft[] {
  const fallbackCurrency =
    session.mapping?.default_currency || session.currencies?.[0] || ''
  const seen = new Set<string>()
  const drafts: AccountDraft[] = []
  for (const match of session.account_matches ?? []) {
    if (seen.has(match.source_value)) continue
    seen.add(match.source_value)
    drafts.push(draftFromMatch(match, fallbackCurrency))
  }
  return drafts
}

function dayInRange(value: string): boolean {
  if (!value) return false
  const day = Number(value)
  return Number.isInteger(day) && day >= 1 && day <= 31
}

function draftIssue(draft: AccountDraft): string | null {
  if (draft.linkedEntityId) return null
  if (!draft.name.trim()) return 'Name this account before confirming.'
  if (draft.cardLast4 && !/^\d{4}$/.test(draft.cardLast4)) {
    return 'Card last 4 must be exactly four digits.'
  }
  if (draft.kind === 'credit') {
    if (draft.statementDay && !dayInRange(draft.statementDay)) {
      return 'Statement day must be between 1 and 31.'
    }
    if (draft.paymentDueDay && !dayInRange(draft.paymentDueDay)) {
      return 'Payment due day must be between 1 and 31.'
    }
  }
  return null
}

function confirmationFromDraft(draft: AccountDraft): CsvImportAccountConfirmation {
  if (draft.linkedEntityId) {
    return {
      source_value: draft.sourceValue,
      proposal_key: draft.proposalKey,
      entity_id: draft.linkedEntityId,
    }
  }
  const credit = draft.kind === 'credit'
  return {
    source_value: draft.sourceValue,
    proposal_key: draft.proposalKey,
    name: draft.name.trim(),
    account_type: credit ? 'liability' : 'asset',
    subtype: credit ? 'credit_card' : null,
    currency: draft.currency || null,
    card_network: credit || draft.cardLast4 ? draft.cardNetwork : null,
    card_last4: draft.cardLast4 || null,
    statement_day: credit && draft.statementDay ? Number(draft.statementDay) : null,
    payment_due_day: credit && draft.paymentDueDay ? Number(draft.paymentDueDay) : null,
  }
}

/** Plain at rest; direct hover/focus reveals a white edit surface with a quiet ring. */
const EDITABLE_SURFACE =
  'rounded-md border border-transparent bg-transparent outline-none ' +
  'transition-[border-color,background-color,box-shadow] duration-150 ' +
  'hover:border-zinc-200 focus-visible:border-zinc-300 focus-visible:bg-white ' +
  'focus-visible:ring-2 focus-visible:ring-zinc-200 disabled:opacity-50'

/**
 * Card outer edge: shadow-as-border (no solid ring/border).
 * Layer 1 = 1px edge, layer 2 = lift, layer 3 = ambient depth.
 */
/**
 * Card width matches the original 2-col layout in max-w-3xl:
 * (48rem − 1rem gap) / 2 = 23.5rem. Do not stretch with the wider page.
 */
const ACCOUNT_CARD_SURFACE =
  'w-[23.5rem] shrink-0 rounded-2xl bg-white p-5 ' +
  'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)] ' +
  'transition-[box-shadow] duration-150 ease-out ' +
  'hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_0_rgba(0,0,0,0.06)]'

function CardFieldLabel({ children }: { children: string }) {
  return <span className="block text-[10px] leading-4 text-zinc-400">{children}</span>
}

/**
 * Top-right network mark: shows the real brand asset (or a quiet text label)
 * with an invisible select layered over it so the mark itself is the editor.
 */
function CardNetworkControl({
  id,
  value,
  sourceValue,
  pending,
  onChange,
}: {
  id: string
  value: CsvImportCardNetwork
  sourceValue: string
  pending: boolean
  onChange: (network: CsvImportCardNetwork) => void
}) {
  const hasLogo =
    value === 'visa' ||
    value === 'mastercard' ||
    value === 'amex' ||
    value === 'unionpay' ||
    value === 'jcb'
  const unset = value === 'generic'
  // Amex/JCB wordmarks sit small in their viewBox — give them more height than Visa/MC.
  const logoClassName =
    value === 'visa' ? 'h-3' : value === 'amex' || value === 'jcb' ? 'h-6' : 'h-4'
  return (
    <span
      className={cn(
        'relative inline-flex min-w-12 items-center justify-center rounded-full bg-white px-2',
        unset || !hasLogo ? 'h-5' : 'h-6',
        'transition-[border-color,background-color,box-shadow] duration-150',
        'has-[select:focus-visible]:ring-2 has-[select:focus-visible]:ring-zinc-200',
        unset
          ? 'border border-dashed border-zinc-300 hover:border-zinc-400'
          : 'border border-transparent hover:border-zinc-200 has-[select:focus-visible]:border-zinc-300'
      )}
    >
      {hasLogo ? (
        <CardNetworkLogo network={value} className={logoClassName} />
      ) : (
        <span className="text-[11px] font-medium leading-none text-zinc-400">Network</span>
      )}
      <select
        id={id}
        value={value}
        disabled={pending}
        aria-label={`Card network for ${sourceValue}`}
        onChange={(event) => onChange(event.target.value as CsvImportCardNetwork)}
        className="absolute inset-0 cursor-pointer opacity-0 disabled:cursor-default"
      >
        {CARD_NETWORK_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </span>
  )
}

function InlineDayInput({
  id,
  value,
  placeholder,
  ariaLabel,
  pending,
  onChange,
}: {
  id: string
  value: string
  placeholder: string
  ariaLabel: string
  pending: boolean
  onChange: (value: string) => void
}) {
  return (
    <input
      id={id}
      type="text"
      inputMode="numeric"
      maxLength={2}
      value={value}
      placeholder={placeholder}
      disabled={pending}
      aria-label={ariaLabel}
      onChange={(event) => onChange(event.target.value.replace(/\D/g, ''))}
      className={cn(
        'mt-0.5 h-5 w-10 rounded-full bg-white px-2 text-center text-[11px] leading-none tabular-nums',
        'text-zinc-700 placeholder:text-zinc-400 outline-none',
        'transition-[border-color,background-color,box-shadow] duration-150',
        'disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-zinc-200',
        value
          ? 'border border-solid border-zinc-300 hover:border-zinc-400 focus-visible:border-zinc-400'
          : 'border border-dashed border-zinc-300 hover:border-zinc-400 focus-visible:border-solid'
      )}
    />
  )
}

function LinkedAccountCard({ draft }: { draft: AccountDraft }) {
  return (
    <li
      data-testid="csv-account-card-linked"
      className={cn('flex min-h-[190px] flex-col justify-between', ACCOUNT_CARD_SURFACE)}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="inline-flex h-7 items-center rounded-full bg-zinc-50 px-2.5 text-[11px] font-medium text-zinc-600">
          In your ledger
        </span>
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={16}
          strokeWidth={1.7}
          className="mt-1 shrink-0 text-[#504B04]"
          aria-hidden
        />
      </div>
      <div className="min-w-0">
        <p className="truncate text-[22px] font-medium tracking-[-0.02em] text-zinc-950">
          {draft.linkedEntityName}
        </p>
      </div>
      <p className="text-[11px] leading-4 text-zinc-500">
        Matched to an existing account — nothing new will be created.
      </p>
    </li>
  )
}

function AccountCard({
  draft,
  index,
  pending,
  onChange,
}: {
  draft: AccountDraft
  index: number
  pending: boolean
  onChange: (next: AccountDraft) => void
}) {
  const credit = draft.kind === 'credit'
  const issue = draftIssue(draft)
  const idBase = `csv-account-${index}`

  return (
    <li
      data-testid="csv-account-card"
      className={cn('flex flex-col', ACCOUNT_CARD_SURFACE)}
    >
      <div className="flex items-center justify-between gap-3">
        <div
          role="radiogroup"
          aria-label={`Account type for ${draft.sourceValue}`}
          className="inline-flex rounded-[8px] bg-[#F7F7F7] p-0.5"
        >
          {(
            [
              ['asset', 'Asset'],
              ['credit', 'Credit card'],
            ] as const
          ).map(([kind, label]) => (
            <button
              key={kind}
              type="button"
              role="radio"
              aria-checked={draft.kind === kind}
              disabled={pending}
              onClick={() => onChange({ ...draft, kind })}
              className={cn(
                'h-5 rounded-[6px] px-2 text-[10px] font-normal',
                'transition-[color,background-color,transform] duration-150',
                'active:scale-[0.96]',
                draft.kind === kind
                  ? 'bg-white text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_5px_12px_rgba(0,0,0,0.03)]'
                  : 'text-zinc-500 hover:text-zinc-700'
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <CardNetworkControl
          id={`${idBase}-network`}
          value={draft.cardNetwork}
          sourceValue={draft.sourceValue}
          pending={pending}
          onChange={(cardNetwork) => onChange({ ...draft, cardNetwork })}
        />
      </div>

      <div className="mt-7 min-w-0">
        <input
          id={`${idBase}-name`}
          type="text"
          value={draft.name}
          disabled={pending}
          aria-label={`Name for account ${draft.sourceValue}`}
          placeholder="Account name"
          onChange={(event) => onChange({ ...draft, name: event.target.value })}
          className={cn(
            '-mx-1.5 w-[calc(100%+12px)] px-1.5 py-0.5',
            'text-[22px] font-medium tracking-[-0.02em] text-zinc-950',
            'placeholder:text-zinc-300',
            EDITABLE_SURFACE
          )}
        />
      </div>

      <div className="mt-7 flex items-end gap-4">
        <div className="min-w-0 shrink-0">
          <CardFieldLabel>Card number</CardFieldLabel>
          <span className="mt-0.5 flex items-center gap-1.5 text-[13px] tabular-nums text-zinc-900">
            <span aria-hidden className="text-zinc-400">
              ••••
            </span>
            <input
              id={`${idBase}-last4`}
              type="text"
              inputMode="numeric"
              maxLength={4}
              value={draft.cardLast4}
              placeholder="0000"
              disabled={pending}
              aria-label={`Card last four digits for ${draft.sourceValue}`}
              onChange={(event) =>
                onChange({
                  ...draft,
                  cardLast4: event.target.value.replace(/\D/g, '').slice(0, 4),
                })
              }
              className={cn(
                'h-5 w-12 rounded-full bg-white px-2 text-center text-[11px] leading-none tabular-nums',
                'text-zinc-700 placeholder:text-zinc-400 outline-none',
                'transition-[border-color,background-color,box-shadow] duration-150',
                'disabled:opacity-50',
                'focus-visible:ring-2 focus-visible:ring-zinc-200',
                draft.cardLast4
                  ? 'border border-solid border-zinc-300 hover:border-zinc-400 focus-visible:border-zinc-400'
                  : 'border border-dashed border-zinc-300 hover:border-zinc-400 focus-visible:border-solid'
              )}
            />
          </span>
        </div>
        {credit ? (
          <>
            <div className="min-w-0 shrink-0">
              <CardFieldLabel>Statement</CardFieldLabel>
              <InlineDayInput
                id={`${idBase}-statement-day`}
                value={draft.statementDay}
                placeholder="5"
                ariaLabel={`Statement day for ${draft.sourceValue}`}
                pending={pending}
                onChange={(statementDay) => onChange({ ...draft, statementDay })}
              />
            </div>
            <div className="min-w-0 shrink-0">
              <CardFieldLabel>Due</CardFieldLabel>
              <InlineDayInput
                id={`${idBase}-payment-due-day`}
                value={draft.paymentDueDay}
                placeholder="25"
                ariaLabel={`Payment due day for ${draft.sourceValue}`}
                pending={pending}
                onChange={(paymentDueDay) => onChange({ ...draft, paymentDueDay })}
              />
            </div>
          </>
        ) : null}
        <div className="ml-auto shrink-0 self-end">
          <CurrencyPicker
            id={`${idBase}-currency`}
            value={draft.currency}
            currencyCodes={CURRENCY_CODES}
            userCurrencyCodes={[draft.currency].filter(Boolean)}
            disabled={pending}
            variant="pill"
            dashed={!draft.currency}
            ariaLabel={`Native currency for ${draft.sourceValue}`}
            onValueChange={(currency) => onChange({ ...draft, currency })}
          />
        </div>
      </div>

      {issue ? (
        <p role="alert" className="mt-3 text-[11px] text-red-600">
          {issue}
        </p>
      ) : null}
    </li>
  )
}

function AccountGroup({
  title,
  drafts,
  pending,
  draftIndex,
  onChange,
}: {
  title: string
  drafts: AccountDraft[]
  pending: boolean
  draftIndex: (draft: AccountDraft) => number
  onChange: (next: AccountDraft) => void
}) {
  if (drafts.length === 0) return null

  return (
    <section className="w-full">
      <h3 className="text-[11px] font-medium text-zinc-500">{title}</h3>
      <ul className="mt-3 flex flex-wrap gap-4" aria-label={title}>
        {drafts.map((draft) =>
          draft.linkedEntityId ? (
            <LinkedAccountCard key={draft.sourceValue} draft={draft} />
          ) : (
            <AccountCard
              key={draft.sourceValue}
              draft={draft}
              index={draftIndex(draft)}
              pending={pending}
              onChange={onChange}
            />
          )
        )}
      </ul>
    </section>
  )
}

export interface CsvImportAccountsConfirmProps {
  session: CsvImportSession
  pending: boolean
  error: string | null
  onConfirm: (accounts: CsvImportAccountConfirmation[]) => void
}

export function CsvImportAccountsConfirm({
  session,
  pending,
  error,
  onConfirm,
}: CsvImportAccountsConfirmProps) {
  const [drafts, setDrafts] = useState<AccountDraft[]>(() => buildDrafts(session))

  useEffect(() => {
    setDrafts(buildDrafts(session))
    // Rebuild only when the session identity changes, not on unrelated session
    // refreshes (which would wipe in-progress edits).
    // biome-ignore lint/correctness/useExhaustiveDependencies: intentional reset keys.
  }, [session.id])

  const canConfirm = drafts.every((draft) => draftIssue(draft) === null)
  const assetDrafts = drafts.filter((draft) => draft.kind === 'asset')
  const creditDrafts = drafts.filter((draft) => draft.kind === 'credit')
  const draftIndex = (draft: AccountDraft) =>
    drafts.findIndex((item) => item.sourceValue === draft.sourceValue)
  const handleDraftChange = (next: AccountDraft) =>
    setDrafts((current) =>
      current.map((item) => (item.sourceValue === next.sourceValue ? next : item))
    )

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="csv-accounts-confirm">
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-8 lg:px-8">
        {/*
          Four fixed-width cards (23.5rem) + three gaps (1rem) = 97rem.
          Cards keep the original max-w-3xl / 2-col width; only the page widens.
        */}
        <div className="mx-auto w-full max-w-[97rem]">
          <p className="text-[10px] font-medium text-zinc-500">Step 1 of 2 · Accounts</p>
          <h2 className="mt-1 text-balance text-xl font-medium tracking-[-0.03em] text-zinc-950">
            Confirm the accounts in this file
          </h2>
          <p className="mt-2 max-w-2xl text-pretty text-xs leading-5 text-zinc-500">
            Vestry found {drafts.length === 1 ? 'one account' : `${drafts.length} accounts`} in
            this CSV. Confirming creates any new accounts in your ledger right away, so the
            transaction review works with real accounts.
          </p>

          {drafts.length === 0 ? (
            <p
              className={cn(
                'mt-6 rounded-xl bg-zinc-50/60 px-4 py-3 text-pretty text-xs leading-5 text-zinc-600',
                'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06)]'
              )}
            >
              No accounts were detected in this file. Transactions will use the account you pick
              during review.
            </p>
          ) : (
            <div className="mt-8 flex flex-col gap-8">
              <AccountGroup
                title="Asset"
                drafts={assetDrafts}
                pending={pending}
                draftIndex={draftIndex}
                onChange={handleDraftChange}
              />
              <AccountGroup
                title="Credit card"
                drafts={creditDrafts}
                pending={pending}
                draftIndex={draftIndex}
                onChange={handleDraftChange}
              />
            </div>
          )}

          {error ? (
            <p role="alert" className="mt-4 text-xs text-red-600">
              {error}
            </p>
          ) : null}
        </div>
      </div>
      <footer className="flex shrink-0 items-center justify-end gap-2 border-t border-zinc-100 bg-white px-6 py-3 lg:px-8">
        <Button
          type="button"
          size="sm"
          disabled={pending || !canConfirm}
          onClick={() => onConfirm(drafts.map(confirmationFromDraft))}
        >
          {pending ? 'Confirming…' : 'Confirm accounts'}
        </Button>
      </footer>
    </div>
  )
}
