import type { Notification } from '@/shared/api/generated/model'

/** Use the event snapshot so older notifications do not inherit today's plan progress. */
export function installmentNotificationSummary(
  item: Pick<Notification, 'title' | 'body' | 'payment_amount' | 'payment_currency'>
) {
  const snapshot = /^(.*?) · ([A-Z]{3}) (-?\d+(?:\.\d+)?) · \d{4}-\d{2}-\d{2}$/.exec(item.body.trim())
  const description = (snapshot?.[1] ?? item.body).trim().replace(/^Installment:\s*/i, '')
  const progress = /\s+\((\d+)\/(\d+)\)$/.exec(description)
  const period = progress ? Number(progress[1]) : 0
  const total = progress ? Number(progress[2]) : 0
  const hasProgress = period > 0 && total >= period
  const name = hasProgress ? description.slice(0, progress!.index).trim() : description
  const title = /^Installment payment posted$/i.test(item.title.trim())
    ? name || 'Installment'
    : item.title.trim().replace(/^Installment:\s*/i, '') || name || 'Installment'
  const amount = item.payment_amount ?? (snapshot ? Number(snapshot[3]) : null)
  const currency = item.payment_currency ?? snapshot?.[2] ?? null

  return {
    title,
    subtitle: hasProgress ? `Payment ${period} of ${total} posted` : 'Payment posted',
    payment: amount != null && Number.isFinite(amount) && currency ? { amount, currency } : null,
  }
}
