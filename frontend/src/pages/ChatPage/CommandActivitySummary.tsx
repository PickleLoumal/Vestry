import { memo, useEffect, useState } from 'react'
import type { VqlActivity } from './vqlActivity'

// Recovered from Codex GT → gE → GCc/k9 and fE (26.1027.30824).
// Keep the one-second clock in the summary, never in the transcript or detail body.
const units = new Map<string, Intl.NumberFormat>()
const unit = (value: number, name: string) => {
  let formatter = units.get(name)
  if (!formatter) {
    formatter = new Intl.NumberFormat('en', { style: 'unit', unit: name, unitDisplay: 'narrow' })
    units.set(name, formatter)
  }
  return formatter.format(value)
}
export function commandElapsedLabel(durationMs: number): string | null {
  const seconds = Math.floor(Math.max(durationMs, 0) / 1000)
  if (seconds < 1) return null
  if (seconds < 60) return unit(seconds, 'second')
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor(seconds / 3600) % 24
  const minutes = Math.floor((seconds % 3600) / 60)
  const rest = seconds % 60
  if (days || hours)
    return [
      ...(days ? [unit(days, 'day')] : []),
      unit(hours, 'hour'),
      unit(minutes, 'minute'),
      unit(rest, 'second'),
    ].join(' ')
  return `${unit(minutes, 'minute')} ${unit(rest, 'second')}`
}

export const CommandActivitySummary = memo(function CommandActivitySummary({
  command,
  status,
  startedAtMs,
  durationMs,
  expanded,
  activity,
}: {
  command: string
  status: 'running' | 'succeeded' | 'failed' | 'cancelled' | 'unknown'
  startedAtMs?: number | null
  durationMs?: number | null
  expanded: boolean
  activity?: VqlActivity | null
}) {
  const [fallbackStart] = useState(() => (status === 'running' ? Date.now() : null))
  const [now, setNow] = useState(Date.now)
  const start = startedAtMs ?? fallbackStart
  useEffect(() => {
    if (status !== 'running' || start == null) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [status, start])
  const elapsed = commandElapsedLabel(
    status === 'running' && start != null ? now - start : (durationMs ?? 0)
  )
  const interrupted = status === 'failed' || status === 'cancelled'
  const target = activity?.target ?? (expanded ? 'command' : command || 'command')
  const interruptedLabel = activity
    ? `${activity.completed} ${target}, command ${status === 'failed' ? 'failed' : 'stopped'}`
    : `${status === 'failed' ? 'Failed' : 'Stopped'} ${target}`
  const label =
    status === 'running'
      ? `${activity ? `${activity.running} ${target}` : 'Running command'}${elapsed ? ` for ${elapsed}` : ''}`
      : status === 'unknown' ? `Result unavailable for ${target}`
      : interrupted
        ? `${interruptedLabel}${elapsed ? ` after ${elapsed}` : ''}`
        : `${activity?.completed ?? 'Ran'} ${target}${elapsed ? ` in ${elapsed}` : ''}`
  return (
    <span className="min-w-0 truncate text-subtle" title={label}>
      {label}
    </span>
  )
})
