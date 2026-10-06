import type {
  InstallmentResponse,
  LedgerPaymentOccurrenceItem,
  SubscriptionResponse,
} from '@/shared/api/generated/model'

type PaymentAmount = { paymentDate: string; amount: number; currency: string }
export type OverviewPayment = PaymentAmount &
  (
    | { kind: 'subscription'; subscription: SubscriptionResponse }
    | { kind: 'installment'; installment: InstallmentResponse; paymentNumber: number | null }
  )

function paymentName(payment: OverviewPayment) {
  return payment.kind === 'subscription' ? payment.subscription.name : payment.installment.name
}

function sortPayments(payments: OverviewPayment[]) {
  return payments.sort(
    (a, b) =>
      a.paymentDate.localeCompare(b.paymentDate) || paymentName(a).localeCompare(paymentName(b))
  )
}

/** Use the server's next date and amounts, including the final-period remainder. */
export function upcomingOverviewPayments(
  subscriptions: SubscriptionResponse[],
  installments: InstallmentResponse[]
): OverviewPayment[] {
  const payments: OverviewPayment[] = subscriptions
    .filter((subscription) => subscription.active && subscription.next_due_date)
    .map((subscription) => ({
      kind: 'subscription',
      subscription,
      paymentDate: subscription.next_due_date as string,
      amount: subscription.amount,
      currency: subscription.currency,
    }))
  for (const installment of installments) {
    if (installment.status !== 'active' || !installment.next_due_date) continue
    const paymentNumber = installment.installments_paid + 1
    if (paymentNumber > installment.installments_total) continue
    const period = installment.schedule?.find((item) => item.sequence === paymentNumber)
    const amount =
      period?.total ??
      (paymentNumber === installment.installments_total
        ? installment.final_payment_amount
        : installment.regular_payment_amount)
    if (amount == null) continue
    payments.push({
      kind: 'installment',
      installment,
      paymentNumber,
      paymentDate: installment.next_due_date,
      amount,
      currency: period?.currency ?? installment.currency,
    })
  }
  return sortPayments(payments).slice(0, 6)
}

/** Calendar facts come from the ledger occurrence projection, never a local schedule. */
export function overviewPaymentsFromOccurrences(
  subscriptions: SubscriptionResponse[],
  installments: InstallmentResponse[],
  occurrences: LedgerPaymentOccurrenceItem[]
): OverviewPayment[] {
  const subscriptionsById = new Map(subscriptions.map((item) => [item.id, item]))
  const installmentsById = new Map(installments.map((item) => [item.id, item]))
  const payments: OverviewPayment[] = []
  for (const occurrence of occurrences) {
    const amount = {
      paymentDate: occurrence.occurrence_date,
      amount: occurrence.amount,
      currency: occurrence.currency,
    }
    if (occurrence.source_type === 'subscription') {
      const subscription = subscriptionsById.get(occurrence.source_id)
      if (subscription) payments.push({ ...amount, kind: 'subscription', subscription })
    } else {
      const installment = installmentsById.get(occurrence.source_id)
      if (installment)
        payments.push({
          ...amount,
          kind: 'installment',
          installment,
          paymentNumber: occurrence.payment_number ?? null,
        })
    }
  }
  return sortPayments(payments)
}
