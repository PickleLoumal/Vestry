import { useEffect, useState } from 'react'

function partsInTimeZone(date: Date, timeZone: string) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(date)
  const year = parts.find((part) => part.type === 'year')?.value ?? '1970'
  const month = parts.find((part) => part.type === 'month')?.value ?? '01'
  const day = parts.find((part) => part.type === 'day')?.value ?? '01'
  return { year, month, day }
}

export function getLocalDateKey(date: Date, timeZone: string): string {
  const { year, month, day } = partsInTimeZone(date, timeZone)
  return `${year}-${month}-${day}`
}

export function getLocalMonthKey(date: Date, timeZone: string): string {
  const { year, month } = partsInTimeZone(date, timeZone)
  return `${year}-${month}`
}

export function dateFromLocalDateKey(dateKey: string): Date {
  const [year = '1970', month = '01', day = '01'] = dateKey.split('-')
  return new Date(Number(year), Number(month) - 1, Number(day))
}

/** Serialize a calendar-widget Date without treating the browser zone as policy. */
export function formatCalendarDateKey(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function formatLongLocalDate(date: Date, timeZone: string): string {
  return date.toLocaleDateString('en-US', {
    timeZone,
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })
}

export function formatLongLocalDateKey(dateKey: string): string {
  const [year = '1970', month = '01', day = '01'] = dateKey.split('-')
  return new Date(Date.UTC(Number(year), Number(month) - 1, Number(day))).toLocaleDateString(
    'en-US',
    {
      timeZone: 'UTC',
      weekday: 'long',
      year: 'numeric',
      month: 'long',
      day: 'numeric',
    }
  )
}

export function msUntilNextLocalDate(date: Date, timeZone: string): number {
  const zone = timeZone
  const { year, month, day } = partsInTimeZone(date, zone)
  // Approximate next midnight in zone via probing UTC hours around the boundary.
  const probe = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day), 12))
  for (let hour = 0; hour < 48; hour += 1) {
    const candidate = new Date(probe.getTime() + hour * 3_600_000)
    const key = getLocalDateKey(candidate, zone)
    if (key > `${year}-${month}-${day}`) {
      return Math.max(1_000, candidate.getTime() - date.getTime())
    }
  }
  return 60_000
}

export function useLocalDateKey(timeZone: string): string {
  const zone = timeZone
  const [dateKey, setDateKey] = useState(() => getLocalDateKey(new Date(), zone))

  useEffect(() => {
    let timeoutId: ReturnType<typeof setTimeout> | null = null

    const syncDateKey = () => {
      setDateKey((current) => {
        const next = getLocalDateKey(new Date(), zone)
        return next === current ? current : next
      })
    }

    const scheduleNextRollover = () => {
      if (timeoutId != null) {
        clearTimeout(timeoutId)
      }
      timeoutId = setTimeout(
        () => {
          syncDateKey()
          scheduleNextRollover()
        },
        msUntilNextLocalDate(new Date(), zone)
      )
    }

    const handleResume = () => {
      syncDateKey()
      scheduleNextRollover()
    }

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        handleResume()
      }
    }

    syncDateKey()
    scheduleNextRollover()
    window.addEventListener('focus', handleResume)
    document.addEventListener('visibilitychange', handleVisibilityChange)

    return () => {
      if (timeoutId != null) {
        clearTimeout(timeoutId)
      }
      window.removeEventListener('focus', handleResume)
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [zone])

  return dateKey
}
