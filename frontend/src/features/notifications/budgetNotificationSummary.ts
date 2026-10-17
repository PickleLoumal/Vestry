/** Read the amounts saved in the alert, not today's changing budget plan. */
export function budgetNotificationSummary(body: string): string {
  const amounts = /^\S+ ([\d,]+(?:\.\d+)?) spent of ([\d,]+(?:\.\d+)?)(?: · | for )/.exec(body)
  if (!amounts) return body
  const spent = Number(amounts[1].replaceAll(',', ''))
  const budget = Number(amounts[2].replaceAll(',', ''))
  if (!Number.isFinite(spent) || !Number.isFinite(budget) || budget <= 0) return body
  return `${Math.round((spent / budget) * 100)}% used`
}
