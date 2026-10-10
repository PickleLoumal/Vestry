import { ChartRevealClip } from '@/components/charts/chart-reveal-clip'
import type { IconSvgElement } from '@hugeicons/react'
import { type ComponentProps, type ReactNode, useId } from 'react'
import { OverviewKpiCard, OverviewKpiValueRow } from './OverviewKpiCard'

const WIDTH = 240
const HEIGHT = 40
const INSET = 1.5
const FAVORABLE = '#2F7D45'
const UNFAVORABLE = '#B45A66'

function sparklineGeometry(values: number[]) {
  const points = values.filter(Number.isFinite)
  if (points.length === 0) return null

  const minimum = Math.min(...points)
  const maximum = Math.max(...points)
  const range = maximum - minimum
  const drawableHeight = HEIGHT - INSET * 2
  const coordinates =
    points.length === 1
      ? [
          { x: 0, y: HEIGHT / 2 },
          { x: WIDTH, y: HEIGHT / 2 },
        ]
      : points.map((value, index) => ({
          x: (index / (points.length - 1)) * WIDTH,
          y: range === 0 ? HEIGHT / 2 : INSET + (1 - (value - minimum) / range) * drawableHeight,
        }))

  const path = [`M ${coordinates[0].x.toFixed(2)} ${coordinates[0].y.toFixed(2)}`]
  for (let index = 0; index < coordinates.length - 1; index += 1) {
    const previous = coordinates[index - 1] ?? coordinates[index]
    const current = coordinates[index]
    const next = coordinates[index + 1]
    const following = coordinates[index + 2] ?? next
    path.push(
      `C ${(current.x + (next.x - previous.x) / 6).toFixed(2)} ${(current.y + (next.y - previous.y) / 6).toFixed(2)} ${(next.x - (following.x - current.x) / 6).toFixed(2)} ${(next.y - (following.y - current.y) / 6).toFixed(2)} ${next.x.toFixed(2)} ${next.y.toFixed(2)}`
    )
  }
  const linePath = path.join(' ')
  const first = coordinates[0]
  const last = coordinates.at(-1) ?? first
  return {
    linePath,
    areaPath: `${linePath} L ${last.x.toFixed(2)} ${first.y.toFixed(2)} L ${first.x.toFixed(2)} ${first.y.toFixed(2)} Z`,
    baselineY: first.y,
  }
}

function FlowSparkline({
  title,
  values,
  invertTrend,
  revealSignature,
}: {
  title: string
  values: number[]
  invertTrend: boolean
  revealSignature?: string
}) {
  const id = useId().replace(/:/g, '')
  const geometry = sparklineGeometry(values)
  if (!geometry) {
    return (
      <div
        className="flex h-10 items-center text-[11px] text-disabled"
        role="img"
        aria-label={`${title} trend unavailable for selected period`}
      >
        —
      </div>
    )
  }

  const aboveColor = invertTrend ? UNFAVORABLE : FAVORABLE
  const belowColor = invertTrend ? FAVORABLE : UNFAVORABLE
  const aboveClip = `flow-above-${id}`
  const belowClip = `flow-below-${id}`
  const aboveFill = `flow-above-fill-${id}`
  const belowFill = `flow-below-fill-${id}`
  const revealClip = `flow-reveal-${id}`

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      preserveAspectRatio="none"
      className="h-10 w-full overflow-visible"
      role="img"
      aria-label={`${title} trend for selected period`}
    >
      <defs>
        <ChartRevealClip
          key={revealSignature ?? 'initial'}
          clipPathId={revealClip}
          height={HEIGHT}
          targetWidth={WIDTH}
          revealEpoch={0}
          padding={2}
        />
        <clipPath id={aboveClip}>
          <rect x={-2} y={-HEIGHT} width={WIDTH + 4} height={HEIGHT + geometry.baselineY} />
        </clipPath>
        <clipPath id={belowClip}>
          <rect
            x={-2}
            y={geometry.baselineY}
            width={WIDTH + 4}
            height={HEIGHT - geometry.baselineY + 2}
          />
        </clipPath>
        <linearGradient
          id={aboveFill}
          data-layer="above-fill"
          gradientUnits="userSpaceOnUse"
          x1="0"
          y1={geometry.baselineY}
          x2="0"
          y2="0"
        >
          <stop offset="0%" stopColor={aboveColor} stopOpacity="0.025" />
          <stop offset="100%" stopColor={aboveColor} stopOpacity="0.1" />
        </linearGradient>
        <linearGradient
          id={belowFill}
          data-layer="below-fill"
          gradientUnits="userSpaceOnUse"
          x1="0"
          y1={geometry.baselineY}
          x2="0"
          y2={HEIGHT}
        >
          <stop offset="0%" stopColor={belowColor} stopOpacity="0.04" />
          <stop offset="100%" stopColor={belowColor} stopOpacity="0.14" />
        </linearGradient>
      </defs>
      <line
        x1={0}
        x2={WIDTH}
        y1={geometry.baselineY}
        y2={geometry.baselineY}
        className="text-disabled"
        stroke="currentColor"
        strokeWidth="1"
        strokeDasharray="3 3"
        vectorEffect="non-scaling-stroke"
        aria-hidden
      />
      <g clipPath={`url(#${revealClip})`}>
        <g data-layer="above-area" clipPath={`url(#${aboveClip})`}>
          <path d={geometry.areaPath} fill={`url(#${aboveFill})`} stroke="none" />
        </g>
        <g data-layer="below-area" clipPath={`url(#${belowClip})`}>
          <path d={geometry.areaPath} fill={`url(#${belowFill})`} stroke="none" />
        </g>
        {[
          { color: aboveColor, clip: aboveClip, layer: 'above-line' },
          { color: belowColor, clip: belowClip, layer: 'below-line' },
        ].map(({ color, clip, layer }) => (
          <g key={clip} data-layer={layer} clipPath={`url(#${clip})`}>
            <path
              d={geometry.linePath}
              fill="none"
              stroke={color}
              strokeOpacity="0.88"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        ))}
      </g>
    </svg>
  )
}

export function FlowTrendKpiCard({
  title,
  titleIcon,
  value,
  change,
  trend,
  invertTrend = false,
  revealSignature,
  valueClassName,
  ...cardProps
}: {
  title: string
  titleIcon: IconSvgElement
  value: ReactNode
  change?: ReactNode
  trend: number[]
  invertTrend?: boolean
  revealSignature?: string
  valueClassName?: string
} & Omit<ComponentProps<typeof OverviewKpiCard>, 'label' | 'titleIcon' | 'children'>) {
  return (
    <OverviewKpiCard label={title} titleIcon={titleIcon} {...cardProps}>
      <OverviewKpiValueRow value={value} change={change} valueClassName={valueClassName} />
      <div className="mt-3 pb-2">
        <FlowSparkline
          title={title}
          values={trend}
          invertTrend={invertTrend}
          revealSignature={revealSignature}
        />
      </div>
    </OverviewKpiCard>
  )
}
