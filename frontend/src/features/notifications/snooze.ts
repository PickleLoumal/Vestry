import { TZDate } from '@date-fns/tz'
import { addDays, addHours, addMonths, nextMonday, set } from 'date-fns'

export function snoozePresets(timezone: string, instant = new Date()) {
  const now = new TZDate(instant, timezone)
  const morning = (date: Date) => set(date, { hours: 9, minutes: 0, seconds: 0, milliseconds: 0 })
  return [
    { label: 'An hour from now', at: addHours(now, 1) },
    { label: 'In 3 hours', at: addHours(now, 3) },
    { label: 'Tomorrow', at: morning(addDays(now, 1)) },
    { label: 'Next week', at: morning(nextMonday(now)) },
    { label: 'A month from now', at: morning(addMonths(now, 1)) },
  ]
}

export function customSnoozeDate(day: string, time: string, timezone: string) {
  const [year, month, date] = day.split('-').map(Number)
  const [hours, minutes] = time.split(':').map(Number)
  const result = new TZDate(year, month - 1, date, hours, minutes, 0, timezone)
  return Number.isFinite(result.getTime()) &&
    result.getHours() === hours &&
    result.getMinutes() === minutes
    ? result
    : null
}

export async function parseSnooze(text: string, timezone: string, instant = new Date()) {
  const { parse } = await import('chrono-node')
  const reference = new TZDate(instant, timezone)
  const result = parse(
    text,
    { instant, timezone: -reference.getTimezoneOffset() },
    { forwardDate: true }
  )[0]
  if (!result || result.index !== 0 || result.text.trim() !== text.trim()) return null
  const parts = result.start
  if (parts.isCertain('timezoneOffset')) return parts.date()
  const year = parts.get('year')
  const month = parts.get('month')
  const day = parts.get('day')
  if (year === null || month === null || day === null) return null
  return new TZDate(
    year,
    month - 1,
    day,
    parts.isCertain('hour') ? (parts.get('hour') ?? 9) : 9,
    parts.get('minute') ?? 0,
    0,
    timezone
  )
}
