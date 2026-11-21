import type { SpendingForecastPoint } from '@/shared/api/generated/model'
import { useReducedMotion } from 'motion/react'
import {
  type ReactElement,
  cloneElement,
  useCallback,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import {
  roundChartCoordinate as round,
  spendingBarGeometry,
  spendingChartColumns,
  spendingChartData,
  spendingChartY,
} from './budgetSpendingChartGeometry'
import '@/components/charts/daily-pace-chart.css'

type Hover = { index: number; y: number | 'keyboard' }
type TooltipProps = {
  active?: boolean
  payload?: { payload: SpendingForecastPoint }[]
}

/** The activity chart keeps its data/column layout in React. Height-only changes
 * update SVG coordinates directly, without rebuilding a chart store each frame. */
export function BudgetSpendingChart({
  data,
  today,
  pace,
  tooltip,
  dateFormatter,
  dateLabel,
  onSelectDate,
}: {
  data: SpendingForecastPoint[]
  today: string
  pace: number | null
  tooltip: ReactElement
  dateFormatter: (date: string) => string
  dateLabel: (date: string) => string
  onSelectDate?: (date: string) => void
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const barsRef = useRef(new Map<string, SVGRectElement>())
  const ticksRef = useRef(new Map<string, SVGTextElement>())
  const averageRef = useRef<SVGLineElement>(null)
  const averageLabelRef = useRef<SVGTextElement>(null)
  const cursorRef = useRef<SVGRectElement>(null)
  const tooltipRef = useRef<HTMLDivElement>(null)
  const box = useRef({ width: 0, height: 0 })
  const tooltipSize = useRef({ width: 0, height: 0 })
  const [width, setWidth] = useState(0)
  const [hover, setHover] = useState<Hover | null>(null)
  const keyboardIndex = useRef<number | null>(null)
  const [dismissed, setDismissed] = useState<Hover | null>(null)
  const reducedMotion = useReducedMotion()
  const id = useId()
  const todayGradient = `budget-today-${id}`
  const comparisonGradient = `budget-comparison-${id}`
  const model = useMemo(() => spendingChartData(data), [data])
  const columns = useMemo(() => spendingChartColumns(width, data.length), [width, data.length])
  const labels = useMemo(
    () =>
      data.map((row) => ({
        tick: dateFormatter(row.month),
        select: dateLabel(row.month),
      })),
    [data, dateFormatter, dateLabel]
  )
  const hasAverage =
    pace != null && Number.isFinite(pace) && pace >= model.domain[0] && pace <= model.domain[1]
  const activeRow = hover ? data[hover.index] : undefined
  const activeSeries = hover ? model.series[hover.index] : undefined
  const hasPayload =
    activeSeries != null && (activeSeries.total != null || activeSeries.comparable != null)
  const tooltipVisible =
    hasPayload && hover != null && (dismissed?.index !== hover.index || dismissed?.y !== hover.y)

  const positionTooltip = useCallback(() => {
    const element = tooltipRef.current
    if (!element || !hover) return
    const chartHeight = Math.round(box.current.height)
    const x = (hover.index + 0.5) * columns.band
    const y = hover.y === 'keyboard' ? (24 + chartHeight) / 2 : hover.y
    const size = tooltipSize.current
    const left = x + 10 + size.width > columns.width ? Math.max(0, x - size.width - 10) : x + 10
    const top =
      y + 10 + size.height > chartHeight - 32
        ? Math.max(24, y - size.height - 10)
        : Math.max(24, y + 10)
    element.style.transform = `translate(${left}px, ${top}px)`
  }, [hover, columns])
  const positionTooltipRef = useRef(positionTooltip)
  useLayoutEffect(() => {
    positionTooltipRef.current = positionTooltip
    // A newly mounted hover cursor needs its height, but pointer movement does
    // not change the bars, scale, ticks or average line.
    cursorRef.current?.setAttribute(
      'height',
      String(Math.max(0, Math.round(box.current.height) - 57))
    )
    positionTooltip()
  }, [positionTooltip])

  const paintHeight = useCallback(() => {
    const height = Math.round(box.current.height)
    svgRef.current?.setAttribute('viewBox', `0 0 ${columns.width} ${height}`)
    for (const layer of ['total', 'comparable'] as const) {
      model.series.forEach((series, index) => {
        const value = series[layer]
        const rect = barsRef.current.get(`${layer}:${data[index].month}`)
        if (!rect || value == null) return
        const geometry = spendingBarGeometry(
          value,
          height,
          model.domain,
          columns.barWidth,
          Boolean(onSelectDate)
        )
        rect.setAttribute('y', String(geometry.y))
        rect.setAttribute('height', String(geometry.height))
        rect.setAttribute('rx', String(geometry.radius))
        rect.setAttribute('ry', String(geometry.radius))
      })
    }
    for (const tick of ticksRef.current.values()) tick.setAttribute('y', String(height - 16))
    if (hasAverage && pace != null) {
      const y = spendingChartY(pace, height, model.domain)
      averageRef.current?.setAttribute('y1', String(y))
      averageRef.current?.setAttribute('y2', String(y))
      averageLabelRef.current?.setAttribute('y', String(y - 8))
    }
    cursorRef.current?.setAttribute('height', String(Math.max(0, height - 57)))
    positionTooltipRef.current()
  }, [columns, data, model, onSelectDate, pace, hasAverage])
  const paintRef = useRef(paintHeight)
  useLayoutEffect(() => {
    paintRef.current = paintHeight
    paintHeight()
  }, [paintHeight])

  useLayoutEffect(() => {
    const container = containerRef.current
    if (!container) return
    const resize = (next: { width: number; height: number }) => {
      const previous = box.current
      if (previous.width === next.width && previous.height === next.height) return
      box.current = { width: next.width, height: next.height }
      if (previous.width !== next.width) setWidth(next.width)
      else paintRef.current()
    }
    resize(container.getBoundingClientRect())
    const observer = new ResizeObserver(([entry]) => {
      if (entry) resize(entry.contentRect)
    })
    observer.observe(container)
    return () => observer.disconnect()
  }, [])

  useLayoutEffect(() => {
    const element = tooltipRef.current
    if (!element || !hasPayload) return
    const measure = () => {
      const bounds = element.getBoundingClientRect()
      tooltipSize.current = { width: bounds.width, height: bounds.height }
      positionTooltipRef.current()
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [hasPayload])

  const pointHover = (clientX: number, clientY: number) => {
    const bounds = containerRef.current?.getBoundingClientRect()
    if (!bounds?.width || !bounds.height || !columns.band) return
    const x = ((clientX - bounds.left) * columns.width) / bounds.width
    const y = ((clientY - bounds.top) * Math.round(box.current.height)) / bounds.height
    if (x < 0 || x > columns.width || y < 24 || y > Math.round(box.current.height) - 32) {
      setHover(null)
      return
    }
    const index = Math.min(data.length - 1, Math.max(0, Math.floor(x / columns.band)))
    setHover((previous) =>
      previous?.index === index && previous.y === y ? previous : { index, y }
    )
  }

  return (
    <div
      ref={containerRef}
      data-budget-spending-chart
      className="pace-activity-palette relative h-full w-full"
      onMouseMove={(event) => pointHover(event.clientX, event.clientY)}
      onMouseLeave={() => setHover(null)}
      onTouchMove={(event) => {
        const touch = event.touches[0]
        if (touch) pointHover(touch.clientX, touch.clientY)
      }}
      onTouchStart={(event) => {
        const touch = event.touches[0]
        if (touch) pointHover(touch.clientX, touch.clientY)
      }}
      onFocus={() => {
        if (keyboardIndex.current == null && data.length) {
          keyboardIndex.current = 0
          setHover({ index: 0, y: 'keyboard' })
        }
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setHover(null)
      }}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          setDismissed(hover)
          return
        }
        if (event.key === 'Enter' && keyboardIndex.current != null) {
          setHover((previous) =>
            previous ? null : { index: keyboardIndex.current ?? 0, y: 'keyboard' }
          )
          return
        }
        if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || !data.length) return
        event.preventDefault()
        const previous = keyboardIndex.current
        const next =
          previous == null
            ? event.key === 'ArrowRight'
              ? 0
              : data.length - 1
            : previous + (event.key === 'ArrowRight' ? 1 : -1)
        if (next < 0 || next >= data.length) return
        keyboardIndex.current = next
        setHover({ index: next, y: 'keyboard' })
      }}
    >
      <svg
        ref={svgRef}
        width="100%"
        height="100%"
        className="block"
        data-spending-surface
        preserveAspectRatio="none"
        role="application"
        // biome-ignore lint/a11y/noNoninteractiveTabindex: Preserve the chart's keyboard entry point and arrow navigation.
        tabIndex={0}
      >
        <title />
        <desc />
        <defs>
          <linearGradient id={todayGradient} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--today-bar-top)" />
            <stop offset="42%" stopColor="var(--today-bar-middle)" />
            <stop offset="100%" stopColor="var(--today-bar-bottom)" />
          </linearGradient>
          <linearGradient id={comparisonGradient} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--pace-activity-comparison-top)" />
            <stop offset="100%" stopColor="var(--pace-activity-comparison-bottom)" />
          </linearGradient>
        </defs>
        {hover && hasPayload ? (
          <rect
            ref={cursorRef}
            data-spending-cursor
            x={hover.index * columns.band}
            y={24.5}
            width={columns.band}
            fill="var(--muted)"
            opacity={0.5}
          />
        ) : null}
        {(['total', 'comparable'] as const).flatMap((layer) =>
          model.series.map((series, index) => {
            const value = series[layer]
            if (value == null || (value === 0 && !onSelectDate)) return null
            const row = data[index]
            const key = `${layer}:${row.month}`
            const current = row.month === today
            const fill = current
              ? `url(#${todayGradient})`
              : layer === 'comparable'
                ? `url(#${comparisonGradient})`
                : row.month > today
                  ? 'var(--muted-foreground)'
                  : 'var(--pace-activity-total)'
            const rect = (
              <rect
                key={key}
                ref={(node) => {
                  if (node) barsRef.current.set(key, node)
                  else barsRef.current.delete(key)
                }}
                data-spending-bar={key}
                x={round(
                  index * columns.band +
                    (layer === 'total' ? columns.offset : columns.comparisonOffset)
                )}
                width={round(columns.barWidth)}
                fill={fill}
                fillOpacity={
                  layer === 'total' ? (current ? 0.22 : row.month > today ? 0.12 : 1) : undefined
                }
              />
            )
            return onSelectDate ? (
              <g
                key={key}
                // biome-ignore lint/a11y/useSemanticElements: SVG bars keep the chart's existing keyboard selection.
                role="button"
                tabIndex={0}
                aria-label={`Select ${labels[index].select}`}
                className="cursor-pointer outline-none focus-visible:stroke-foreground focus-visible:stroke-2"
                onClick={() => onSelectDate(row.month)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    onSelectDate(row.month)
                  }
                }}
              >
                {rect}
              </g>
            ) : (
              <g key={key}>{rect}</g>
            )
          })
        )}
        {hasAverage ? (
          <line
            ref={averageRef}
            data-spending-average
            x1={0}
            x2={columns.width}
            stroke="var(--muted-foreground)"
            strokeWidth={3}
            strokeOpacity={0.18}
          />
        ) : null}
        {data.map((row, index) => (
          <text
            key={row.month}
            ref={(node) => {
              if (node) ticksRef.current.set(row.month, node)
              else ticksRef.current.delete(row.month)
            }}
            data-spending-tick
            x={(index + 0.5) * columns.band}
            dy={9}
            textAnchor="middle"
            fill={row.month === today ? 'var(--pace-activity-blue)' : 'var(--muted-foreground)'}
            fontSize={11}
            fontWeight={500}
          >
            {labels[index].tick}
          </text>
        ))}
        {hasAverage ? (
          <text
            ref={averageLabelRef}
            data-spending-average-label
            x={columns.width - 8}
            textAnchor="end"
            fill="var(--muted-foreground)"
            fontSize={11}
          >
            Average
          </text>
        ) : null}
      </svg>
      <div
        ref={tooltipRef}
        tabIndex={-1}
        style={{
          visibility: tooltipVisible ? 'visible' : 'hidden',
          position: 'absolute',
          top: 0,
          left: 0,
          pointerEvents: 'none',
          transition: !reducedMotion && hasPayload ? 'transform 400ms ease' : undefined,
        }}
      >
        {cloneElement(tooltip as ReactElement<TooltipProps>, {
          active: Boolean(hasPayload),
          payload: activeRow ? [{ payload: activeRow }] : [],
        })}
      </div>
    </div>
  )
}
