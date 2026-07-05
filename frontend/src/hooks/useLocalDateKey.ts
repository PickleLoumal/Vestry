import { useEffect, useState } from 'react'

export function getLocalDateKey(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function getLocalMonthKey(date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  return `${year}-${month}`
}

export function dateFromLocalDateKey(dateKey: string): Date {
  const [year = '1970', month = '01', day = '01'] = dateKey.split('-')
  return new Date(Number(year), Number(month) - 1, Number(day))
}

export function formatLongLocalDate(date = new Date()): string {
  return date.toLocaleDateString('en-US', {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })
}

export function formatLongLocalDateKey(dateKey: string): string {
  return formatLongLocalDate(dateFromLocalDateKey(dateKey))
}

export function msUntilNextLocalDate(date = new Date()): number {
  const nextLocalDate = new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1, 0, 0, 1)
  return Math.max(1_000, nextLocalDate.getTime() - date.getTime())
}

export function useLocalDateKey(): string {
  const [dateKey, setDateKey] = useState(() => getLocalDateKey())

  useEffect(() => {
    let timeoutId: ReturnType<typeof setTimeout> | null = null

    const syncDateKey = () => {
      setDateKey((current) => {
        const next = getLocalDateKey()
        return next === current ? current : next
      })
    }

    const scheduleNextRollover = () => {
      if (timeoutId != null) {
        clearTimeout(timeoutId)
      }
      timeoutId = setTimeout(() => {
        syncDateKey()
        scheduleNextRollover()
      }, msUntilNextLocalDate())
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
  }, [])

  return dateKey
}
