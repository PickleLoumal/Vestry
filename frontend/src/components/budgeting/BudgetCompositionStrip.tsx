import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export type BudgetCompositionSegment = {
  key: string
  label: string
  amount: number
  color?: string | null
}

/** Earth palette — shared visual language with the proposal budget card. */
export const BUDGET_COMPOSITION_PALETTE = [
  '#93A4ACCC',
  '#B09580CC',
  '#819C7BCC',
  '#D8D0BECC',
  '#C18E78CC',
  '#D3AA77CC',
  '#969696CC',
  '#9D8BA2CC',
  '#8FA0B8CC',
  '#B8A76ECC',
  '#B98C8CCC',
  '#A5AD91CC',
] as const

export const BUDGET_COMPOSITION_BUFFER_COLOR = 'var(--progress-track)'

export function createBudgetCompositionColorMap(
  segments: Pick<BudgetCompositionSegment, 'key' | 'amount'>[]
): ReadonlyMap<string, string> {
  const sorted = [...segments].sort(
    (a, b) => Number(a.amount === 0) - Number(b.amount === 0) || b.amount - a.amount
  )
  return new Map(
    sorted.map((segment, index) => [
      segment.key,
      BUDGET_COMPOSITION_PALETTE[index % BUDGET_COMPOSITION_PALETTE.length],
    ])
  )
}

export function formatBudgetCompositionShare(share: number): string {
  return new Intl.NumberFormat('en', {
    style: 'percent',
    minimumFractionDigits: 0,
    maximumFractionDigits: share > 0 && share < 0.01 ? 1 : 0,
  }).format(share)
}

export function BudgetCompositionStrip({
  segments,
  bufferAmount = null,
  bufferLabel = 'Unallocated',
  colors,
  highlightedKey,
  onHighlightedKeyChange,
  ariaLabel,
  className,
  sortByAmount = true,
  renderTooltip,
}: {
  segments: BudgetCompositionSegment[]
  bufferAmount?: number | null
  bufferLabel?: string
  colors?: ReadonlyMap<string, string>
  highlightedKey?: string | null
  onHighlightedKeyChange?: (key: string | null) => void
  ariaLabel: string
  className?: string
  sortByAmount?: boolean
  renderTooltip?: (segment: BudgetCompositionSegment) => ReactNode
}) {
  const positionedSegments = [
    ...segments
      .filter((segment) => segment.amount > 0)
      .map((segment) => ({
        ...segment,
        color: segment.color ?? colors?.get(segment.key) ?? BUDGET_COMPOSITION_BUFFER_COLOR,
      })),
    ...(bufferAmount !== null && bufferAmount > 0.005
      ? [
          {
            key: 'buffer',
            label: bufferLabel,
            amount: bufferAmount,
            color: BUDGET_COMPOSITION_BUFFER_COLOR,
          },
        ]
      : []),
  ]
  if (sortByAmount) positionedSegments.sort((a, b) => b.amount - a.amount)

  const total = positionedSegments.reduce((sum, segment) => sum + segment.amount, 0)
  if (total <= 0) return null

  let startPercent = 0
  const positioned = positionedSegments.map((segment, index) => {
    const widthPercent = (segment.amount / total) * 100
    const entry = { ...segment, index, startPercent, widthPercent }
    startPercent += widthPercent
    return entry
  })

  return (
    <div
      className={cn('relative h-1.5 w-full rounded-full bg-muted', className)}
      aria-label={ariaLabel}
    >
      {positioned.map((segment) => {
        // Tiny segments must stay inside their share instead of overlapping the next one.
        const gap = `min(1px, ${segment.widthPercent / 4}%)`
        const leftGap = segment.index > 0 ? gap : '0px'
        const rightGap = segment.index < positioned.length - 1 ? gap : '0px'
        const active = highlightedKey === segment.key
        const muted = highlightedKey !== null && highlightedKey !== undefined && !active
        return (
          <span
            key={segment.key}
            className="absolute top-0 h-full rounded-full transition-[filter,opacity,transform] duration-150"
            onMouseEnter={() => onHighlightedKeyChange?.(segment.key)}
            onMouseLeave={() => onHighlightedKeyChange?.(null)}
            onFocus={() => onHighlightedKeyChange?.(segment.key)}
            onBlur={() => onHighlightedKeyChange?.(null)}
            title={renderTooltip ? undefined : segment.label}
            style={{
              left: `calc(${segment.startPercent}% + ${leftGap})`,
              width: `calc(${segment.widthPercent}% - ${leftGap} - ${rightGap})`,
              backgroundColor: segment.color,
              filter: active ? 'saturate(1.1) brightness(0.94)' : undefined,
              opacity: muted ? 0.42 : 1,
              transform: active ? 'scaleY(1.7)' : undefined,
              zIndex: active ? 1 : undefined,
            }}
          >
            {renderTooltip && (
              <Tooltip className="h-full w-full align-top">
                <TooltipTrigger asChild>
                  <span
                    role="img"
                    aria-label={segment.label}
                    // biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users need focus access to each chart segment's tooltip.
                    tabIndex={0}
                    className="block h-full w-full rounded-full outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  />
                </TooltipTrigger>
                <TooltipContent>{renderTooltip(segment)}</TooltipContent>
              </Tooltip>
            )}
          </span>
        )
      })}
    </div>
  )
}
