import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Separator } from '@/components/ui/separator'
import { Spinner } from '@/components/ui/spinner'

import type { InstallmentSettlePreviewData, InstallmentSettleRequestInput } from './api'
import { currencyMinorUnits, deriveFeeAllocationPreview } from './installmentPolicy'

function formatMoney(amount: number, currency: string): string {
  const fractionDigits = currencyMinorUnits(currency)
  return new Intl.NumberFormat('en-HK', {
    style: 'currency',
    currency,
    currencyDisplay: 'narrowSymbol',
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(amount)
}

function formatDateLabel(value?: string | null): string {
  if (!value) return '—'
  const parsed = new Date(`${value}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return value

  return new Intl.DateTimeFormat('en-HK', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

function formatFrequencyLabel(value?: string | null): string {
  if (value === 'weekly') return 'Weekly'
  if (value === 'yearly') return 'Yearly'
  return 'Monthly'
}

function SummaryRow({
  label,
  value,
}: {
  label: string
  value: string
}) {
  return (
    <div className="flex items-start justify-between gap-6 border-b border-zinc-100 py-3 last:border-b-0">
      <span className="text-[11px] font-medium tracking-tight text-zinc-500">{label}</span>
      <span className="max-w-[60%] text-right text-sm text-zinc-900">{value}</span>
    </div>
  )
}

interface InstallmentConfirmationSheetProps {
  open: boolean
  preview: InstallmentSettlePreviewData | null
  draft: InstallmentSettleRequestInput | null
  accountLabel?: string
  categoryLabel?: string
  submitError?: string | null
  isSubmitting?: boolean
  onBack: () => void
  onConfirm: () => void
  onOpenChange: (open: boolean) => void
}

export function InstallmentConfirmationSheet({
  open,
  preview,
  draft,
  accountLabel,
  categoryLabel,
  submitError,
  isSubmitting = false,
  onBack,
  onConfirm,
  onOpenChange,
}: InstallmentConfirmationSheetProps) {
  if (!preview || !draft) return null

  const summary = preview.summary
  const feeMode =
    draft.fee_total != null ? 'fee_total' : draft.fee_per_period != null ? 'fee_per_period' : 'none'
  const feePreview = deriveFeeAllocationPreview({
    feeMode,
    installmentsTotal: summary.installments_total,
    feeTotal: String(summary.fee_total ?? ''),
    feePerPeriod: String(summary.fee_per_period ?? ''),
    currency: summary.currency,
  })
  const headlineTone = preview.record_first_payment
    ? 'The first period will be posted immediately at settle.'
    : 'This action only creates the installment setup. The first charge stays pending.'

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[94vh] max-w-5xl overflow-y-auto border-0 bg-transparent p-0 shadow-none font-sans tracking-[-0.01em]">
        <DialogHeader className="sr-only">
          <DialogTitle>Installment confirmation sheet</DialogTitle>
          <DialogDescription>Review the settlement snapshot before confirming.</DialogDescription>
        </DialogHeader>

        <Card className="bg-white shadow-none">
          <CardHeader className="space-y-5 pb-8">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="max-w-3xl space-y-3">
                <CardTitle className="text-3xl font-semibold tracking-tight text-zinc-900">
                  Confirmation sheet
                </CardTitle>
                <p className="text-sm text-zinc-500">
                  Check the posting decision, fee treatment, and schedule before creating the
                  installment contract.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline" className="border-zinc-200 bg-white text-zinc-600">
                  Immutable snapshot
                </Badge>
                <Badge
                  variant="outline"
                  className={
                    preview.record_first_payment
                      ? 'border-zinc-900 bg-zinc-900 text-white'
                      : 'border-zinc-200 bg-zinc-50 text-zinc-600'
                  }
                >
                  {preview.record_first_payment ? 'Setup + first payment' : 'Setup only'}
                </Badge>
              </div>
            </div>
          </CardHeader>

          <CardContent className="space-y-8">
            {submitError && (
              <Alert variant="destructive" className="border-red-200 bg-red-50 text-red-700">
                <AlertTitle>Unable to confirm</AlertTitle>
                <AlertDescription>{submitError}</AlertDescription>
              </Alert>
            )}

            <Alert className="border-zinc-200 bg-zinc-50 text-zinc-900">
              <AlertTitle className="text-zinc-900">Settlement decision</AlertTitle>
              <AlertDescription className="text-zinc-600">{headlineTone}</AlertDescription>
            </Alert>

            <Alert className="border-zinc-200 bg-white text-zinc-900">
              <AlertTitle className="text-zinc-900">Analytics policy</AlertTitle>
              <AlertDescription className="text-zinc-600">
                The original purchase remains counted. Balance adjustments and future principal
                charges are excluded; finance fees remain separately recognized expenses.
              </AlertDescription>
            </Alert>

            <div className="grid gap-4 md:grid-cols-4">
              <div className="rounded-2xl border border-zinc-100 p-4">
                <p className="text-[11px] font-medium tracking-tight text-zinc-500">Total</p>
                <p className="mt-2 text-2xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                  {formatMoney(summary.total_amount, summary.currency)}
                </p>
              </div>

              <div className="rounded-2xl border border-zinc-100 p-4">
                <p className="text-[11px] font-medium tracking-tight text-zinc-500">Per period</p>
                <p className="mt-2 text-2xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                  {formatMoney(summary.installment_amount, summary.currency)}
                </p>
              </div>

              <div className="rounded-2xl border border-zinc-100 p-4">
                <p className="text-[11px] font-medium tracking-tight text-zinc-500">
                  Installments paid after settle
                </p>
                <p className="mt-2 text-2xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                  {preview.installments_paid_after_settle} / {summary.installments_total}
                </p>
              </div>

              <div className="rounded-2xl border border-zinc-100 p-4">
                <p className="text-[11px] font-medium tracking-tight text-zinc-500">
                  Next due date
                </p>
                <p className="mt-2 text-2xl font-semibold tracking-tight text-zinc-900">
                  {formatDateLabel(preview.next_due_date ?? summary.next_due_date)}
                </p>
              </div>
            </div>

            <div className="grid gap-8 lg:grid-cols-[1.05fr_0.95fr]">
              <section className="space-y-4">
                <div className="space-y-1">
                  <h3 className="text-lg font-semibold tracking-tight text-zinc-900">Snapshot</h3>
                  <p className="text-sm text-zinc-500">
                    These values are frozen into the confirmation record when you confirm.
                  </p>
                </div>

                <div className="rounded-2xl border border-zinc-100 px-5">
                  <SummaryRow label="Name" value={summary.name} />
                  <SummaryRow label="Account" value={accountLabel ?? summary.account_id} />
                  <SummaryRow label="Category" value={categoryLabel ?? 'Uncategorized'} />
                  <SummaryRow label="Frequency" value={formatFrequencyLabel(summary.frequency)} />
                  <SummaryRow label="Tenor" value={`${summary.installments_total} periods`} />
                  <SummaryRow label="Settle date" value={formatDateLabel(summary.settle_date)} />
                  <SummaryRow
                    label="First due date"
                    value={formatDateLabel(summary.first_due_date)}
                  />
                  <SummaryRow
                    label="First payment date"
                    value={formatDateLabel(summary.first_payment_date)}
                  />
                  <SummaryRow
                    label="Auto post"
                    value={summary.auto_post ? 'Enabled' : 'Disabled'}
                  />
                  <SummaryRow
                    label="Fee mode"
                    value={
                      feeMode === 'fee_total'
                        ? 'Total fee input'
                        : feeMode === 'fee_per_period'
                          ? 'Per-period fee input'
                          : 'No fee'
                    }
                  />
                  <SummaryRow
                    label="Derived fee per period"
                    value={formatMoney(feePreview.derivedFeePerPeriod, summary.currency)}
                  />
                  <SummaryRow
                    label="Last period fee"
                    value={formatMoney(feePreview.lastPeriodFee, summary.currency)}
                  />
                  <SummaryRow
                    label="Future principal excluded"
                    value={summary.exclude_from_budget || summary.exclude_from_ei ? 'Yes' : 'No'}
                  />
                  <SummaryRow
                    label="Source transaction"
                    value={draft.source_transaction_id ?? '—'}
                  />
                  <SummaryRow
                    label="Statement amount"
                    value={
                      summary.conversion_context?.statement_amount != null
                        ? formatMoney(summary.conversion_context.statement_amount, summary.currency)
                        : '—'
                    }
                  />
                  <SummaryRow
                    label="Statement period"
                    value={
                      summary.conversion_context?.statement_period_start ||
                      summary.conversion_context?.statement_period_end
                        ? `${formatDateLabel(summary.conversion_context?.statement_period_start)} to ${formatDateLabel(summary.conversion_context?.statement_period_end)}`
                        : '—'
                    }
                  />
                  <SummaryRow
                    label="Statement note"
                    value={summary.conversion_context?.statement_note ?? '—'}
                  />
                  <SummaryRow label="Notes" value={summary.notes ?? '—'} />
                </div>
              </section>

              <section className="space-y-4">
                <div className="space-y-1">
                  <h3 className="text-lg font-semibold tracking-tight text-zinc-900">Timeline</h3>
                  <p className="text-sm text-zinc-500">
                    Preview of the installment cadence and the fee-bearing charge schedule the
                    backend will create.
                  </p>
                </div>

                <div className="rounded-2xl border border-zinc-100 p-4">
                  <div className="space-y-3">
                    {preview.timeline.map((entry, index) => (
                      <div
                        key={`${entry.sequence}-${entry.due_date}`}
                        className="rounded-xl bg-zinc-50 p-4"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="space-y-1">
                            <div className="flex items-center gap-2">
                              <span className="text-sm font-semibold text-zinc-900">
                                Period {entry.sequence}
                              </span>
                              {entry.recorded_at_settle && (
                                <Badge
                                  variant="outline"
                                  className="border-zinc-200 bg-white text-zinc-600"
                                >
                                  Recorded at settle
                                </Badge>
                              )}
                            </div>
                            <p className="text-sm text-zinc-500">
                              Due {formatDateLabel(entry.due_date)}
                            </p>
                          </div>

                          <p className="text-base font-semibold text-zinc-900 tabular-nums">
                            {formatMoney(entry.amount, entry.currency)}
                          </p>
                        </div>

                        {index < preview.timeline.length - 1 && (
                          <Separator className="mt-4 bg-zinc-100" />
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              </section>
            </div>
          </CardContent>

          <CardFooter className="justify-end gap-3 pt-2">
            <Button type="button" variant="ghost" onClick={onBack} className="shadow-none">
              Back
            </Button>
            <Button
              type="button"
              onClick={onConfirm}
              disabled={isSubmitting}
              aria-busy={isSubmitting}
              className="shadow-none"
            >
              {isSubmitting ? (
                <>
                  <Spinner data-icon="inline-start" className="text-primary-foreground" />
                  Confirming...
                </>
              ) : (
                'Confirm settlement'
              )}
            </Button>
          </CardFooter>
        </Card>
      </DialogContent>
    </Dialog>
  )
}
