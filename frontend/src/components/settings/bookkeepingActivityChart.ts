export type ActivityData = {
  start_date: string
  end_date: string
  days: { date: string; count: number }[]
}

export type ActivityView = 'daily' | 'weekly' | 'cumulative'

function addDays(date: string, days: number) {
  const value = new Date(`${date}T00:00:00.000Z`)
  value.setUTCDate(value.getUTCDate() + days)
  return value.toISOString().slice(0, 10)
}

function weekStart(date: string) {
  const value = new Date(`${date}T00:00:00.000Z`)
  return addDays(date, -value.getUTCDay())
}

// Recovered from Codex 26.1007.30912: y9i / O9i in app-initial-6350d04672d0.js.
export function dailyActivityLevels(counts: number[]) {
  const positive = counts.filter((count) => count > 0).sort((a, b) => a - b)
  const index = (positive.length - 1) * 0.95
  const lower = Math.floor(index)
  const base = positive[lower] ?? 0
  const ceiling = base + ((positive[lower + 1] ?? base) - base) * (index - lower)
  return counts.map((count) => {
    if (count <= 0 || ceiling <= 0) return 0
    const ratio = count / ceiling
    return ratio > 0.75 ? 4 : ratio > 0.5 ? 3 : ratio > 0.25 ? 2 : 1
  })
}

export function bookkeepingActivityChart(data: ActivityData, view: ActivityView) {
  // Vestry supplies the account-local date window. UTC arithmetic preserves those
  // date keys across browser time zones and daylight-saving changes.
  const start = weekStart(data.start_date)
  const end = weekStart(data.end_date)
  const columns =
    Math.round((Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 604800000) + 1
  const byDate = new Map<string, number>()
  for (const day of data.days) {
    if (day.date < data.start_date || day.date > data.end_date) continue
    byDate.set(day.date, (byDate.get(day.date) ?? 0) + Math.max(0, day.count))
  }
  const counts = Array.from(
    { length: columns * 7 },
    (_, index) => byDate.get(addDays(start, index)) ?? 0
  )
  const weekly = Array.from({ length: columns }, (_, column) =>
    counts.slice(column * 7, column * 7 + 7).reduce((sum, count) => sum + count, 0)
  )
  let total = 0
  const cumulative = weekly.map((count) => {
    total += count
    return total
  })
  const values = view === 'cumulative' ? cumulative : weekly
  const maximum = Math.max(0, ...values)
  // Codex S9i / w9i: nonzero columns occupy at least one cell, from bottom up.
  const levels =
    view === 'daily'
      ? dailyActivityLevels(counts)
      : counts.map((_, index) => {
          const height =
            maximum > 0 ? Math.ceil(((values[Math.floor(index / 7)] ?? 0) / maximum) * 7) : 0
          return height > 0 && 7 - (index % 7) <= height ? 4 : 0
        })
  const firstMonth = new Date(`${start}T00:00:00Z`)
  const lastMonth = new Date(`${data.end_date}T00:00:00Z`)
  const monthCount = Math.min(
    12,
    (lastMonth.getUTCFullYear() - firstMonth.getUTCFullYear()) * 12 +
      lastMonth.getUTCMonth() -
      firstMonth.getUTCMonth() +
      1
  )
  const months = Array.from({ length: monthCount }, (_, index) => {
    const date = new Date(
      Date.UTC(lastMonth.getUTCFullYear(), lastMonth.getUTCMonth() - monthCount + index + 1, 1)
    )
    return {
      date: date.toISOString(),
      label: date.toLocaleDateString('en-US', { month: 'short', timeZone: 'UTC' }),
    }
  })
  return {
    columns,
    levels,
    counts,
    values,
    months,
    total,
    dates: counts.map((_, index) => addDays(start, index)),
  }
}
