import type { AiUsageDailyPoint } from '@/shared/api/generated/model'

export function usageMonthBounds(month: string, today: string) {
  const [year, number] = month.split('-').map(Number)
  const last = new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10)
  return { start: `${month}-01`, end: month === today.slice(0, 7) ? today : last, last }
}

export function shiftUsageMonth(month: string, delta: number) {
  const [year, number] = month.split('-').map(Number)
  return new Date(Date.UTC(year, number - 1 + delta, 1)).toISOString().slice(0, 7)
}

export function usageDateLabel(date: string, monthOnly = false) {
  const key = date.length === 7 ? `${date}-01` : date
  return new Date(`${key}T00:00:00Z`).toLocaleDateString('en-US', {
    month: monthOnly ? 'long' : 'short',
    ...(monthOnly ? { year: 'numeric' } : { day: 'numeric' }),
    timeZone: 'UTC',
  })
}

export function monthlyUsageDays(points: AiUsageDailyPoint[], start: string, end: string) {
  const byDate = new Map(points.map((point) => [point.date, point]))
  const cursor = new Date(`${start}T00:00:00Z`)
  const days: { date: string; tokens: number; requests: number }[] = []
  while (cursor.toISOString().slice(0, 10) <= end) {
    const date = cursor.toISOString().slice(0, 10)
    const point = byDate.get(date)
    days.push({ date, tokens: point?.total_tokens ?? 0, requests: point?.requests ?? 0 })
    cursor.setUTCDate(cursor.getUTCDate() + 1)
  }
  return days
}

export function projectMonthlyUsage(
  points: AiUsageDailyPoint[],
  start: string,
  today: string,
  last: string,
  limit: number
) {
  const days = monthlyUsageDays(points, start, today)
  const window = days.slice(-7)
  const dailyAverage = window.reduce((sum, day) => sum + day.tokens, 0) / window.length
  const used = days.reduce((sum, day) => sum + day.tokens, 0)
  const remainingDays = Number(last.slice(-2)) - Number(today.slice(-2))
  const projected = Math.round(used + dailyAverage * remainingDays)
  let limitDate: string | null = null
  if (dailyAverage > 0 && projected > limit) {
    const date = new Date(`${today}T00:00:00Z`)
    date.setUTCDate(date.getUTCDate() + Math.max(0, Math.ceil((limit - used) / dailyAverage)))
    limitDate = date.toISOString().slice(0, 10)
  }
  return { dailyAverage, projected, limitDate, windowDays: window.length }
}
