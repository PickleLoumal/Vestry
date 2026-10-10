import { cn } from '@/lib/utils'

export type MatchConfidence = 'high' | 'medium' | 'low'

const CONFIDENCE_BARS: Record<MatchConfidence, number> = { high: 3, medium: 2, low: 1 }

/** Restrained, single-step accents — emerald / amber / muted zinc. */
const CONFIDENCE_STYLE: Record<MatchConfidence, { bar: string; text: string }> = {
  high: { bar: 'bg-emerald-600/80', text: 'text-emerald-ink' },
  medium: { bar: 'bg-amber-500/80', text: 'text-amber-ink' },
  low: { bar: 'bg-zinc-400', text: 'text-muted-foreground' },
}

interface ConfidenceMeterProps {
  level: MatchConfidence
  percent: number
  title?: string
  /** When false, only the signal bars render; percent stays on title/aria-label. */
  showPercent?: boolean
  'aria-label'?: string
}

export function ConfidenceMeter({
  level,
  percent,
  title,
  showPercent = true,
  'aria-label': ariaLabel,
}: ConfidenceMeterProps) {
  const filled = CONFIDENCE_BARS[level]
  const style = CONFIDENCE_STYLE[level]
  return (
    <span
      className={cn('inline-flex items-center', showPercent && 'gap-1.5')}
      title={title}
      aria-label={ariaLabel}
    >
      <span className="flex items-end gap-[2px]" aria-hidden>
        {[0, 1, 2].map((bar) => (
          <span
            key={bar}
            className={cn('w-[3px] rounded-[1px]', bar < filled ? style.bar : 'bg-surface-pressed')}
            style={{ height: `${5 + bar * 2}px` }}
          />
        ))}
      </span>
      {showPercent ? (
        <span className={cn('text-[11px] tabular-nums tracking-tight', style.text)}>{percent}%</span>
      ) : null}
    </span>
  )
}
