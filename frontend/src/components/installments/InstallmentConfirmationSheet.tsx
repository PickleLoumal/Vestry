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
import { Spinner } from '@/components/ui/spinner'

import type { InstallmentPreviewData, InstallmentPreviewInput } from './api'
import { currencyMinorUnits } from './installmentPolicy'

function formatMoney(amount: number, currency: string): string {
  const digits = currencyMinorUnits(currency)
  return new Intl.NumberFormat('en-HK', {
    style: 'currency',
    currency,
    currencyDisplay: 'narrowSymbol',
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(amount)
}

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const parsed = new Date(`${value}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return value
  return new Intl.DateTimeFormat('en-HK', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

function SummaryRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-6 border-b border-zinc-100 py-3 last:border-b-0">
      <span className="text-[11px] font-medium tracking-tight text-zinc-500">{label}</span>
      <span className="max-w-[62%] text-right text-sm text-zinc-900">{value}</span>
    </div>
  )
}

interface InstallmentConfirmationSheetProps {
  mode?: 'create' | 'edit'
  open: boolean
  preview: InstallmentPreviewData | null
  draft: InstallmentPreviewInput | null
  accountLabel?: string
  categoryLabel?: string
  submitError?: string | null
  isSubmitting?: boolean
  onBack: () => void
  onConfirm: () => void
  onOpenChange: (open: boolean) => void
}

export function InstallmentConfirmationSheet({
  mode = 'create',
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
  const { summary, schedule } = preview
  const recordsFirstPayment = Boolean(summary.first_payment_date)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[94vh] max-w-5xl overflow-y-auto border-0 bg-transparent p-0 shadow-none font-sans tracking-[-0.01em]">
        <DialogHeader className="sr-only">
          <DialogTitle>Installment contract preview</DialogTitle>
          <DialogDescription>
            Review the backend-derived accounting contract before saving.
          </DialogDescription>
        </DialogHeader>

        <Card className="bg-white shadow-none">
          <CardHeader className="space-y-5 pb-8">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="max-w-3xl space-y-3">
                <CardTitle className="text-3xl font-semibold tracking-tight text-zinc-900">
                  Contract preview
                </CardTitle>
                <p className="text-sm text-zinc-500">
                  These figures come from the backend contract and are the values that will be
                  persisted.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Badge variant="outline">
                  {mode === 'edit' ? 'Revised contract' : 'Contract v2'}
                </Badge>
                <Badge variant="outline">
                  {mode === 'edit'
                    ? 'Update unpaid periods · billed payments unchanged'
                    : recordsFirstPayment
                      ? 'Create + payment 1'
                      : 'Create only'}
                </Badge>
              </div>
            </div>
          </CardHeader>

          <CardContent className="space-y-8">
            {submitError && (
              <Alert variant="destructive">
                <AlertTitle>Unable to create</AlertTitle>
                <AlertDescription>{submitError}</AlertDescription>
              </Alert>
            )}

            <Alert className="border-zinc-200 bg-zinc-50 text-zinc-900">
              <AlertTitle>Amount interpretation</AlertTitle>
              <AlertDescription className="text-zinc-600">
                {summary.amount_basis === 'repayment_total'
                  ? 'The supplied amount is the final repayment total and already includes every fee.'
                  : summary.amount_basis === 'principal_total'
                    ? 'The supplied amount is total principal; fees are added to derive repayment.'
                    : summary.amount_basis === 'repayment_per_period'
                      ? 'The supplied amount is one cash payment with fees included.'
                      : 'The supplied amount is one period of principal; fees are added separately.'}
              </AlertDescription>
            </Alert>

            <div className="grid gap-4 md:grid-cols-5">
              {[
                ['Repayment', summary.repayment_total],
                ['Principal', summary.principal_total],
                ['Total fee', summary.fee_total],
                ['Regular payment', summary.regular_payment_amount],
                ['Final payment', summary.final_payment_amount],
              ].map(([label, amount]) => (
                <div key={String(label)} className="rounded-2xl border border-zinc-100 p-4">
                  <p className="text-[11px] font-medium text-zinc-500">{label}</p>
                  <p className="mt-2 text-xl font-semibold text-zinc-900 tabular-nums">
                    {formatMoney(Number(amount), summary.currency)}
                  </p>
                </div>
              ))}
            </div>

            <div className="grid gap-8 lg:grid-cols-[0.9fr_1.1fr]">
              <section className="space-y-4">
                <div>
                  <h3 className="text-lg font-semibold text-zinc-900">Contract</h3>
                  <p className="text-sm text-zinc-500">Source semantics and posting policy.</p>
                </div>
                <div className="rounded-2xl border border-zinc-100 px-5">
                  <SummaryRow label="Name" value={summary.name} />
                  <SummaryRow label="Account" value={accountLabel ?? summary.account_id} />
                  <SummaryRow label="Category" value={categoryLabel ?? 'Uncategorized'} />
                  <SummaryRow label="Origin" value={summary.origin.replaceAll('_', ' ')} />
                  <SummaryRow label="Tenor" value={`${summary.installments_total} periods`} />
                  <SummaryRow label="First due" value={formatDate(summary.start_date)} />
                  <SummaryRow label="Next due" value={formatDate(summary.next_due_date)} />
                  <SummaryRow
                    label="Record payment 1"
                    value={formatDate(summary.first_payment_date)}
                  />
                  <SummaryRow
                    label="Fee input"
                    value={
                      summary.fee_basis === 'none'
                        ? 'No fee'
                        : `${summary.fee_basis.replace('_', ' ')} · ${formatMoney(
                            Number(summary.fee_amount),
                            summary.currency
                          )}`
                    }
                  />
                  <SummaryRow
                    label="Auto post"
                    value={summary.auto_post ? 'Enabled' : 'Disabled'}
                  />
                  <SummaryRow
                    label="Statement principal"
                    value={
                      summary.conversion_context?.statement_amount != null
                        ? formatMoney(
                            Number(summary.conversion_context.statement_amount),
                            summary.currency
                          )
                        : '—'
                    }
                  />
                  <SummaryRow label="Notes" value={summary.notes ?? '—'} />
                </div>
              </section>

              <section className="space-y-4">
                <div>
                  <h3 className="text-lg font-semibold text-zinc-900">Authoritative schedule</h3>
                  <p className="text-sm text-zinc-500">
                    Principal and fee are shown separately; the final period absorbs rounding.
                  </p>
                </div>
                <div className="space-y-2 rounded-2xl border border-zinc-100 p-4">
                  {schedule.map((entry) => (
                    <div
                      key={entry.sequence}
                      className="grid grid-cols-[auto_1fr_auto] items-center gap-4 rounded-xl bg-zinc-50 p-4"
                    >
                      <Badge variant="outline">{entry.sequence}</Badge>
                      <div>
                        <p className="text-sm font-medium text-zinc-900">
                          {formatDate(entry.due_date)}
                        </p>
                        <p className="text-xs text-zinc-500">
                          Principal {formatMoney(entry.principal, entry.currency)} · Fee{' '}
                          {formatMoney(entry.fee, entry.currency)}
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="font-semibold text-zinc-900 tabular-nums">
                          {formatMoney(entry.total, entry.currency)}
                        </p>
                        <p className="text-xs text-zinc-500">
                          {entry.progress.replaceAll('_', ' ')}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          </CardContent>

          <CardFooter className="justify-end gap-3 pt-2">
            <Button type="button" variant="ghost" onClick={onBack}>
              Back
            </Button>
            <Button
              type="button"
              onClick={onConfirm}
              disabled={isSubmitting}
              aria-busy={isSubmitting}
            >
              {isSubmitting ? (
                <>
                  <Spinner data-icon="inline-start" className="text-primary-foreground" />
                  Creating…
                </>
              ) : mode === 'edit' ? (
                'Save changes'
              ) : (
                'Create installment'
              )}
            </Button>
          </CardFooter>
        </Card>
      </DialogContent>
    </Dialog>
  )
}
