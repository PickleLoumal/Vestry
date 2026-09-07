import type {
  SubscriptionOccurrenceResponse,
  SubscriptionResponse,
} from '@/shared/api/generated/model'

export function toCalendarDateKey(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function parseLocalDate(iso: string): Date | null {
  const [year, month, day] = iso.slice(0, 10).split('-').map(Number)
  if (!year || !month || !day) return null
  return new Date(year, month - 1, day)
}

/** Group subscriptions by due date (YYYY-MM-DD) within the visible month. */
export function buildSubscriptionDueDateMap(
  items: SubscriptionResponse[],
  occurrences: SubscriptionOccurrenceResponse[],
  monthDate: Date
) {
  const byDate = new Map<string, Map<string, SubscriptionResponse>>()
  if (!Array.isArray(occurrences)) return new Map<string, SubscriptionResponse[]>()

  const addSubscriptionDate = (dateKey: string, item: SubscriptionResponse) => {
    const dueDate = parseLocalDate(dateKey)
    if (!dueDate) return
    if (
      dueDate.getFullYear() !== monthDate.getFullYear() ||
      dueDate.getMonth() !== monthDate.getMonth()
    ) {
      return
    }

    const entries = byDate.get(dateKey) ?? new Map<string, SubscriptionResponse>()
    entries.set(item.id, item)
    byDate.set(dateKey, entries)
  }

  const subscriptionsById = new Map(items.map((item) => [item.id, item]))
  for (const occurrence of occurrences) {
    const item = subscriptionsById.get(occurrence.subscription_id)
    if (item) addSubscriptionDate(occurrence.due_date, item)
  }

  return new Map(
    Array.from(byDate.entries()).map(([key, dueItems]) => [
      key,
      Array.from(dueItems.values()).sort((a, b) => a.name.localeCompare(b.name)),
    ])
  )
}

/** Local dates for react-day-picker `modifiers.marked` from YYYY-MM-DD keys. */
export function dateKeysToLocalDates(dateKeys: Iterable<string>): Date[] {
  const dates: Date[] = []
  for (const key of dateKeys) {
    const date = parseLocalDate(key)
    if (date) dates.push(date)
  }
  return dates
}
