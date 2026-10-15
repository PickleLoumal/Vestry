import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { Clock03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useReducedMotion } from 'motion/react'
import { useLayoutEffect, useRef, useState } from 'react'

export type Period = '3m' | '6m' | '30d' | 'mtd' | 'last_month' | 'ytd' | 'custom'

export const PERIOD_PRESET_OPTIONS: readonly {
  value: Exclude<Period, 'custom'>
  label: string
}[] = [
  { value: '3m', label: '3M' },
  { value: '6m', label: '6M' },
  { value: '30d', label: '30d' },
  { value: 'mtd', label: 'MTD' },
  { value: 'last_month', label: 'Last month' },
  { value: 'ytd', label: 'YTD' },
]

interface PeriodSelectorProps {
  value: Period
  onChange: (period: Period) => void
  onCustomRequest: () => void
  /** Preset family, named for its temporal semantics rather than its host page. */
  variant?: 'rolling-calendar'
  /** Resolved YYYY-MM-DD bounds for the active period (preset or custom). */
  startDate?: string
  endDate?: string
  /** IANA timezone used to resolve the period bounds and label the clock tooltip. */
  timezone: string
  className?: string
  /** Accessible name for the control group. */
  'aria-label'?: string
}

function parseLocalYmd(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map((x) => Number.parseInt(x, 10))
  return new Date(y, m - 1, d)
}

/** e.g. "Jun 01 - Jun 30" */
export function formatPeriodRangeLabel(startDate?: string, endDate?: string): string {
  if (!startDate || !endDate) return 'Select range'
  const fmt = (ymd: string) => {
    const date = parseLocalYmd(ymd)
    const month = date.toLocaleDateString('en-US', { month: 'short' })
    const day = date.getDate().toString().padStart(2, '0')
    return `${month} ${day}`
  }
  return `${fmt(startDate)} - ${fmt(endDate)}`
}

export function formatTimezoneLabel(timezone: string, date = new Date()): string {
  const region = timezone.split('/').at(-1)?.replaceAll('_', ' ') || timezone
  try {
    const offsetPart = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      timeZoneName: 'longOffset',
    })
      .formatToParts(date)
      .find((part) => part.type === 'timeZoneName')?.value
    const offsetMatch = (offsetPart ?? 'GMT').match(/^GMT(?:([+-])(\d{2}):?(\d{2})?)?$/)
    const offset = offsetMatch?.[1]
      ? `UTC${offsetMatch[1]}${Number(offsetMatch[2])}${offsetMatch[3] && offsetMatch[3] !== '00' ? `:${offsetMatch[3]}` : ''}`
      : 'UTC+0'
    return `${region} · ${offset}`
  } catch {
    return region
  }
}

export function PeriodSelector({
  value,
  onChange,
  onCustomRequest,
  variant = 'rolling-calendar',
  startDate,
  endDate,
  timezone,
  className,
  'aria-label': ariaLabel = 'Date range',
}: PeriodSelectorProps) {
  const presetsRef = useRef<HTMLDivElement>(null)
  const previousValue = useRef(value)
  const reducedMotion = useReducedMotion()
  const [pill, setPill] = useState({ left: 0, width: 0, animate: false })

  useLayoutEffect(() => {
    const active = presetsRef.current?.querySelector<HTMLButtonElement>(
      'button[aria-pressed="true"]'
    )
    const changed = previousValue.current !== value
    previousValue.current = value
    setPill({
      left: active?.offsetLeft ?? 0,
      width: active?.offsetWidth ?? 0,
      animate: changed && value !== 'custom',
    })
  }, [value])

  useLayoutEffect(() => {
    const container = presetsRef.current
    if (!container) return
    // Resize only changes local geometry; never animate a page/layout relocation.
    const observer = new ResizeObserver(() => {
      const active = container.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')
      setPill((current) => {
        const left = active?.offsetLeft ?? 0
        const width = active?.offsetWidth ?? 0
        return current.left === left && current.width === width
          ? current
          : { left, width, animate: false }
      })
    })
    observer.observe(container)
    for (const child of container.querySelectorAll('button')) observer.observe(child)
    return () => observer.disconnect()
  }, [])

  const rangeLabel = formatPeriodRangeLabel(startDate, endDate)
  const timezoneLabel = formatTimezoneLabel(timezone)

  return (
    <fieldset
      className={cn(
        'vestry-period-selector vestry-type-small m-0 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 border-0 p-0',
        variant === 'rolling-calendar' && 'vestry-period-selector--rolling-calendar',
        className
      )}
      data-period-variant={variant}
      aria-label={ariaLabel}
    >
      <button
        type="button"
        onClick={onCustomRequest}
        aria-label={`Custom date range: ${rangeLabel}`}
        aria-pressed={value === 'custom'}
        className={cn(
          // Fixed width so "Jun 01 - Jun 30" vs "Jun 19 - Jul 18" does not shift the toolbar.
          'inline-flex h-7 w-[8.5rem] shrink-0 items-center justify-between gap-1.5 rounded-[8px] border border-border bg-background px-2.5 text-[12px] font-medium tracking-[-0.01em] transition-colors',
          'text-strong hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
          value === 'custom' && 'bg-surface-soft'
        )}
      >
        <span className="min-w-0 flex-1 truncate text-left tabular-nums">{rangeLabel}</span>
        <HugeiconsIcon
          icon={ArrowDown01Icon}
          size={13}
          strokeWidth={1.7}
          className="shrink-0 text-subtle"
          aria-hidden
        />
      </button>

      <div className="flex min-w-0 items-center gap-1">
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`Time zone: ${timezoneLabel}`}
              className="mr-0.5 inline-flex shrink-0 cursor-help rounded-sm border-0 bg-transparent p-0 text-subtle outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
            >
              <HugeiconsIcon icon={Clock03Icon} size={14} strokeWidth={1.7} aria-hidden />
            </button>
          </TooltipTrigger>
          <TooltipContent side="top">{timezoneLabel}</TooltipContent>
        </Tooltip>
        <div ref={presetsRef} className="relative isolate flex items-center gap-1">
          <motion.span
            initial={false}
            animate={{ x: pill.left, width: pill.width }}
            transition={{
              duration: pill.animate && !reducedMotion ? 0.22 : 0,
              ease: [0.22, 1, 0.36, 1],
            }}
            className="pointer-events-none absolute inset-y-0 left-0 rounded-full bg-muted"
            style={{ visibility: pill.width > 0 ? 'visible' : 'hidden' }}
            aria-hidden="true"
          />
          {PERIOD_PRESET_OPTIONS.map((option) => {
            const active = value === option.value
            return (
              <button
                key={option.value}
                type="button"
                onClick={() => onChange(option.value)}
                aria-pressed={active}
                className={cn(
                  'relative rounded-full px-2.5 py-1 text-[12px] font-medium tracking-[-0.01em] transition-colors',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
                  active ? 'text-foreground' : 'text-secondary-text hover:text-foreground'
                )}
              >
                <span className="relative">{option.label}</span>
              </button>
            )
          })}
        </div>
      </div>
    </fieldset>
  )
}
