import { TransactionReviewDetailShell } from '@/components/transactions/review-detail'
import { Button } from '@/components/ui/Button'
import { useEffect, useState } from 'react'
import type {
  CsvImportRecurringCandidate,
  CsvImportRecurringClassification,
  CsvImportRecurringDetails,
} from './types'

const inputClassName =
  'h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 text-[13px] text-zinc-800 outline-none transition focus:border-zinc-400 focus:ring-2 focus:ring-zinc-100 disabled:bg-zinc-50 disabled:text-zinc-400'

function initialDetails(
  candidate: CsvImportRecurringCandidate,
  fallbackDate?: string | null
): CsvImportRecurringDetails {
  return {
    ...candidate.details,
    name: candidate.details.name || candidate.merchant,
    currency: candidate.details.currency || candidate.currency || '',
    frequency: candidate.details.frequency || candidate.cadence || 'monthly',
    amount: candidate.details.amount || (candidate.amount ? String(candidate.amount) : ''),
    billing_anchor_date: candidate.details.billing_anchor_date || fallbackDate || '',
    start_date: candidate.details.start_date || fallbackDate || '',
    installments_total: candidate.details.installments_total ?? 12,
    installments_paid: candidate.details.installments_paid ?? Math.min(candidate.occurrences, 11),
  }
}

export function CsvImportRecurringReviewDetail({
  candidate,
  fallbackDate,
  pending,
  onSave,
}: {
  candidate: CsvImportRecurringCandidate
  fallbackDate?: string | null
  pending: boolean
  onSave: (
    candidateId: string,
    classification: CsvImportRecurringClassification,
    details: CsvImportRecurringDetails
  ) => void
}) {
  const [classification, setClassification] = useState<CsvImportRecurringClassification>(
    candidate.classification ?? candidate.detected_kind
  )
  const [details, setDetails] = useState<CsvImportRecurringDetails>(() =>
    initialDetails(candidate, fallbackDate)
  )

  useEffect(() => {
    setClassification(candidate.classification ?? candidate.detected_kind)
    setDetails(initialDetails(candidate, fallbackDate))
  }, [candidate, fallbackDate])

  const updateDetail = <Key extends keyof CsvImportRecurringDetails>(
    key: Key,
    value: CsvImportRecurringDetails[Key]
  ) => setDetails((current) => ({ ...current, [key]: value }))

  const input = (
    label: string,
    key: keyof CsvImportRecurringDetails,
    options?: { type?: 'text' | 'number' | 'date'; min?: number }
  ) => (
    <label className="space-y-1.5 text-[11px] font-medium text-zinc-500">
      <span>{label}</span>
      <input
        aria-label={label}
        type={options?.type ?? 'text'}
        min={options?.min}
        step={options?.type === 'number' ? 'any' : undefined}
        disabled={pending}
        value={String(details[key] ?? '')}
        onChange={(event) => {
          const value = event.target.value
          if (key === 'installments_total' || key === 'installments_paid') {
            updateDetail(key, value === '' ? null : Number(value))
          } else {
            updateDetail(key, value as never)
          }
        }}
        className={inputClassName}
      />
    </label>
  )

  const subscriptionComplete = Boolean(
    details.name &&
      details.amount &&
      details.currency &&
      details.frequency &&
      details.billing_anchor_date
  )
  const installmentComplete = Boolean(
    details.name &&
      details.currency &&
      details.frequency &&
      details.installments_total &&
      details.installments_paid !== null &&
      details.installments_paid !== undefined &&
      details.installment_amount &&
      details.total_amount &&
      details.start_date
  )
  const canSave =
    classification === 'not_recurring' ||
    (classification === 'subscription' ? subscriptionComplete : installmentComplete)

  return (
    <TransactionReviewDetailShell ariaLabel="Recurring item review">
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6 lg:px-8">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-400">
              Recurring review
            </p>
            <h2 className="mt-1 text-[18px] font-semibold tracking-tight text-zinc-950">
              {candidate.merchant}
            </h2>
            <p className="mt-1 text-[12px] tabular-nums text-zinc-500">
              {candidate.occurrences} payments detected · {candidate.cadence}
            </p>
          </div>
          <span
            className={
              candidate.review_status === 'confirmed'
                ? 'rounded-full bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-700'
                : 'rounded-full bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-700'
            }
          >
            {candidate.review_status === 'confirmed' ? 'Confirmed' : 'Needs review'}
          </span>
        </div>

        <section className="mt-7">
          <label className="space-y-1.5 text-[11px] font-medium text-zinc-500">
            <span>What is this?</span>
            <select
              aria-label="Recurring type"
              disabled={pending}
              value={classification}
              onChange={(event) =>
                setClassification(event.target.value as CsvImportRecurringClassification)
              }
              className={inputClassName}
            >
              <option value="subscription">Subscription</option>
              <option value="installment">Installment plan</option>
              <option value="not_recurring">Not recurring</option>
            </select>
          </label>
        </section>

        {classification === 'subscription' ? (
          <section className="mt-6 grid grid-cols-2 gap-3" aria-label="Subscription details">
            <div className="col-span-2">{input('Name', 'name')}</div>
            {input('Amount', 'amount', { type: 'number', min: 0 })}
            {input('Currency', 'currency')}
            <label className="space-y-1.5 text-[11px] font-medium text-zinc-500">
              <span>Cadence</span>
              <select
                aria-label="Cadence"
                disabled={pending}
                value={details.frequency ?? 'monthly'}
                onChange={(event) =>
                  updateDetail(
                    'frequency',
                    event.target.value as CsvImportRecurringDetails['frequency']
                  )
                }
                className={inputClassName}
              >
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
                <option value="yearly">Yearly</option>
              </select>
            </label>
            {input('Billing anchor', 'billing_anchor_date', { type: 'date' })}
          </section>
        ) : classification === 'installment' ? (
          <section className="mt-6 grid grid-cols-2 gap-3" aria-label="Installment details">
            <div className="col-span-2">{input('Plan name', 'name')}</div>
            {input('Payment per period', 'installment_amount', { type: 'number', min: 0 })}
            {input('Currency', 'currency')}
            {input('Total installments', 'installments_total', { type: 'number', min: 2 })}
            {input('Already paid', 'installments_paid', { type: 'number', min: 0 })}
            {input('Total repayment', 'total_amount', { type: 'number', min: 0 })}
            {input('Original principal', 'original_amount', { type: 'number', min: 0 })}
            {input('Total fees', 'fee_total', { type: 'number', min: 0 })}
            {input('Fee per period', 'fee_per_period', { type: 'number', min: 0 })}
            {input('First payment date', 'start_date', { type: 'date' })}
            <label className="space-y-1.5 text-[11px] font-medium text-zinc-500">
              <span>Cadence</span>
              <select
                aria-label="Installment cadence"
                disabled={pending}
                value={details.frequency ?? 'monthly'}
                onChange={(event) =>
                  updateDetail(
                    'frequency',
                    event.target.value as CsvImportRecurringDetails['frequency']
                  )
                }
                className={inputClassName}
              >
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
                <option value="yearly">Yearly</option>
              </select>
            </label>
            <p className="col-span-2 mt-1 text-[11px] leading-5 text-zinc-400">
              Progress is saved as {details.installments_paid ?? 0} of{' '}
              {details.installments_total ?? '—'} payments completed. Fees can be left blank when
              the plan has none.
            </p>
          </section>
        ) : (
          <p className="mt-6 rounded-lg bg-zinc-50 px-3 py-3 text-[12px] leading-5 text-zinc-600">
            These transactions stay imported normally, but no recurring item will be created.
          </p>
        )}
      </div>
      <footer className="flex shrink-0 items-center justify-end border-t border-zinc-100 px-6 py-3 lg:px-8">
        <Button
          type="button"
          size="sm"
          disabled={pending || !canSave}
          onClick={() => onSave(candidate.id, classification, details)}
        >
          {pending ? 'Saving…' : candidate.review_status === 'confirmed' ? 'Update' : 'Confirm'}
        </Button>
      </footer>
    </TransactionReviewDetailShell>
  )
}
