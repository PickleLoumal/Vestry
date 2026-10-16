import { getLocalDateKey, useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'

export function formatMessageTimestamp(date: Date, timeZone: string, todayKey: string): string {
  const dateKey = getLocalDateKey(date, timeZone)
  const daysAgo = Math.round((Date.parse(todayKey) - Date.parse(dateKey)) / 86_400_000)
  const time = date.toLocaleTimeString('en-US', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  })
  if (daysAgo === 0) return time
  const day =
    daysAgo === 1
      ? 'Yesterday'
      : daysAgo > 1 && daysAgo < 7
        ? date.toLocaleDateString('en-US', { timeZone, weekday: 'long' })
        : date.toLocaleDateString('en-US', {
            timeZone,
            month: 'short',
            day: 'numeric',
            ...(dateKey.slice(0, 4) !== todayKey.slice(0, 4) ? { year: 'numeric' } : {}),
          })
  return `${day} ${time}`
}

function TimestampLabel({ date, className }: { date: Date; className?: string }) {
  const timeZone = useProfileTimezone()
  const todayKey = useLocalDateKey(timeZone)
  return (
    <time
      dateTime={date.toISOString()}
      className={cn(
        'pointer-events-none shrink-0 whitespace-nowrap text-[12px] leading-6 text-subtle opacity-0 transition-opacity duration-150 motion-reduce:transition-none',
        className
      )}
    >
      {formatMessageTimestamp(date, timeZone, todayKey)}
    </time>
  )
}

export function MessageTimestamp({
  timestamp,
  className,
}: {
  timestamp?: string
  className?: string
}) {
  if (!timestamp) return null
  const date = new Date(timestamp)
  if (!Number.isFinite(date.getTime())) return null
  return <TimestampLabel date={date} className={className} />
}
