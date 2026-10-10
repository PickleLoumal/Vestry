'use client'

import { curveMonotoneX } from '@visx/curve'
import { Area as AreaPath, LinePath } from '@visx/shape'
import { ticks as d3Ticks } from 'd3-array'
import { useId } from 'react'
import { chartCssVars, useChartStable, useYScale } from './chart-context'
import { niceTimeTickDates } from './x-axis'

// CurveFactory type - simplified version compatible with visx
// biome-ignore lint/suspicious/noExplicitAny: d3 curve factory type
type CurveFactory = any

const DEFAULT_UP_COLOR = '#059669'
const DEFAULT_DOWN_COLOR = '#e11d48'
const PILL_HEIGHT = 20
const PILL_FONT_SIZE = 10.5
/** Rough average glyph width for the 10.5px pill font — SVG has no text measurement pre-render. */
const PILL_CHAR_WIDTH = 6
/** Left inset of the floating y tick labels (the plot itself is full-bleed). */
const TICK_LABEL_INSET = 8

const defaultTickFormatter = (value: number) =>
  new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(value)

function isSeriesVisiblePhase(phase: string): boolean {
  return phase === 'revealing' || phase === 'ready' || phase === 'exitingReady'
}

function clampBaselineY(rawY: number | undefined, innerHeight: number): number {
  return Math.min(Math.max(rawY ?? innerHeight, 0), innerHeight)
}

export interface BaselineDeltaSeriesProps {
  /** Key in data holding delta values (absolute value − baseline). */
  dataKey: string
  /** Line color above the baseline. Default: emerald. */
  upColor?: string
  /** Line color below the baseline. Default: rose. */
  downColor?: string
  strokeWidth?: number
  curve?: CurveFactory
  /** Peak fill opacity of the below-baseline wash. Default: 0.16 */
  fillOpacity?: number
}

/**
 * Perplexity-style baseline delta series: line stroked green above / red below
 * the baseline (delta 0), with subtle gradient washes on both sides of the
 * baseline.
 *
 * Expects data pre-transformed to deltas so the chart shell computes a tight
 * y-domain. Pair with `BaselineDeltaChrome` for grid, labels and the baseline.
 */
export function BaselineDeltaSeries({
  dataKey,
  upColor = DEFAULT_UP_COLOR,
  downColor = DEFAULT_DOWN_COLOR,
  strokeWidth = 1.75,
  curve = curveMonotoneX,
  fillOpacity = 0.16,
}: BaselineDeltaSeriesProps) {
  const { renderData, xScale, xAccessor, innerWidth, innerHeight, chartPhase } = useChartStable()
  const yScale = useYScale()
  const uid = useId()

  if (innerWidth <= 0 || innerHeight <= 0) return null

  const clipAboveId = `baseline-above-${uid}`
  const clipBelowId = `baseline-below-${uid}`
  const upFillId = `baseline-up-fill-${uid}`
  const downFillId = `baseline-down-fill-${uid}`
  const upShadowId = `baseline-up-shadow-${uid}`

  const baselineY = clampBaselineY(yScale(0), innerHeight)
  const hasAboveRegion = baselineY > 0.5
  const hasBelowRegion = baselineY < innerHeight - 0.5

  const getX = (d: Record<string, unknown>) => xScale(xAccessor(d)) ?? 0
  const getY = (d: Record<string, unknown>) => {
    const value = d[dataKey]
    return typeof value === 'number' ? (yScale(value) ?? baselineY) : baselineY
  }

  const showSeries = isSeriesVisiblePhase(chartPhase) && renderData.length > 1
  if (!showSeries) return null

  return (
    <>
      <defs>
        <clipPath id={clipAboveId}>
          <rect
            x={-strokeWidth}
            y={-innerHeight}
            width={innerWidth + strokeWidth * 2}
            height={innerHeight + baselineY}
          />
        </clipPath>
        <clipPath id={clipBelowId}>
          <rect
            x={-strokeWidth}
            y={baselineY}
            width={innerWidth + strokeWidth * 2}
            height={innerHeight - baselineY + strokeWidth * 2}
          />
        </clipPath>
        {hasAboveRegion ? (
          <linearGradient
            id={upFillId}
            gradientUnits="userSpaceOnUse"
            x1={0}
            y1={baselineY}
            x2={0}
            y2={0}
          >
            <stop offset={0} stopColor={upColor} stopOpacity={fillOpacity * 0.18} />
            <stop offset={1} stopColor={upColor} stopOpacity={fillOpacity * 0.72} />
          </linearGradient>
        ) : null}
        <filter
          id={upShadowId}
          x="-8%"
          y="-8%"
          width="116%"
          height="116%"
          colorInterpolationFilters="sRGB"
        >
          <feDropShadow dx="0" dy="2" stdDeviation="2" floodColor={upColor} floodOpacity="0.22" />
        </filter>
        {hasBelowRegion ? (
          <linearGradient
            id={downFillId}
            gradientUnits="userSpaceOnUse"
            x1={0}
            y1={baselineY}
            x2={0}
            y2={innerHeight}
          >
            <stop offset={0} stopColor={downColor} stopOpacity={fillOpacity * 0.3} />
            <stop offset={1} stopColor={downColor} stopOpacity={fillOpacity} />
          </linearGradient>
        ) : null}
      </defs>

      {hasAboveRegion ? (
        <g clipPath={`url(#${clipAboveId})`}>
          <AreaPath
            data={renderData}
            curve={curve}
            x={getX}
            y0={() => baselineY}
            y1={getY}
            fill={`url(#${upFillId})`}
          />
        </g>
      ) : null}
      {hasBelowRegion ? (
        <g clipPath={`url(#${clipBelowId})`}>
          <AreaPath
            data={renderData}
            curve={curve}
            x={getX}
            y0={() => baselineY}
            y1={getY}
            fill={`url(#${downFillId})`}
          />
        </g>
      ) : null}
      <g clipPath={`url(#${clipAboveId})`}>
        <LinePath
          data={renderData}
          curve={curve}
          x={getX}
          y={getY}
          stroke={upColor}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeLinejoin="round"
          filter={`url(#${upShadowId})`}
        />
      </g>
      <g clipPath={`url(#${clipBelowId})`}>
        <LinePath
          data={renderData}
          curve={curve}
          x={getX}
          y={getY}
          stroke={downColor}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
    </>
  )
}

BaselineDeltaSeries.displayName = 'BaselineDeltaSeries'

export interface BaselineDeltaChromeProps {
  /** Absolute value the deltas are measured against; drives the y tick labels. */
  baselineValue?: number
  /** Right-aligned pill label rendered on the baseline (e.g. "Start HK$83,800"). */
  baselineLabel?: string
  /** Target count of horizontal grid rows / y tick labels. Default: 5 */
  tickCount?: number
  /** Formats absolute y tick labels. Default: en-US grouping, no decimals. */
  tickFormatter?: (value: number) => string
  /** Render absolute-value tick labels along the left edge. Default: true */
  showTickLabels?: boolean
  /** Render vertical gridlines at nice time ticks (match `XAxis tickMode="nice"`). */
  showVerticalGrid?: boolean
  /** Target count of vertical time gridlines. Default: 5 */
  verticalTickCount?: number
}

/**
 * Chart chrome for `BaselineDeltaSeries`: horizontal gridlines at *nice
 * absolute values* (ticks are computed in absolute space, then mapped back to
 * the delta scale), floating y tick labels, optional vertical time gridlines,
 * the dashed baseline and its pill label.
 *
 * Registered as clip-excluded in the chart shell so it stays visible during
 * the series reveal animation.
 */
export function BaselineDeltaChrome({
  baselineValue = 0,
  baselineLabel,
  tickCount = 5,
  tickFormatter = defaultTickFormatter,
  showTickLabels = true,
  showVerticalGrid = false,
  verticalTickCount = 5,
}: BaselineDeltaChromeProps) {
  const { xScale, innerWidth, innerHeight } = useChartStable()
  const yScale = useYScale()

  if (innerWidth <= 0 || innerHeight <= 0) return null

  const baselineY = clampBaselineY(yScale(0), innerHeight)

  // Nice ticks in absolute space (e.g. 78,000 / 80,000) instead of the offset
  // values a delta-space scale would produce.
  const [deltaMin = 0, deltaMax = 0] = yScale.domain()
  const absTicks = d3Ticks(deltaMin + baselineValue, deltaMax + baselineValue, tickCount)
  const rows = absTicks
    .map((absValue) => ({ absValue, y: yScale(absValue - baselineValue) ?? Number.NaN }))
    .filter((row) => Number.isFinite(row.y) && row.y >= 0 && row.y <= innerHeight)

  const verticalDates = showVerticalGrid ? niceTimeTickDates(xScale, verticalTickCount) : []

  const pillText = baselineLabel ?? null
  const pillWidth = pillText ? Math.round(pillText.length * PILL_CHAR_WIDTH) + 18 : 0
  const pillX = Math.max(0, innerWidth - pillWidth - 8)
  const pillY = Math.min(Math.max(baselineY - PILL_HEIGHT / 2, 2), innerHeight - PILL_HEIGHT - 2)

  return (
    <>
      {verticalDates.map((date) => {
        const x = xScale(date)
        if (x == null || x < 0.5 || x > innerWidth - 0.5) return null
        return (
          <line
            key={date.getTime()}
            x1={x}
            x2={x}
            y1={0}
            y2={innerHeight}
            stroke={chartCssVars.grid}
            strokeWidth={1}
            strokeOpacity={0.4}
          />
        )
      })}

      {rows.map((row) => (
        <line
          key={row.absValue}
          x1={0}
          x2={innerWidth}
          y1={row.y}
          y2={row.y}
          stroke={chartCssVars.grid}
          strokeWidth={1}
          strokeOpacity={0.4}
        />
      ))}

      <line
        x1={0}
        x2={innerWidth}
        y1={baselineY}
        y2={baselineY}
        stroke="var(--chart-foreground-muted, var(--muted-foreground))"
        strokeWidth={1}
        strokeDasharray="4,4"
        strokeOpacity={0.9}
      />

      {showTickLabels
        ? rows.map((row) => {
            if (row.y < 10 || row.y > innerHeight - 4) return null
            return (
              <text
                key={row.absValue}
                x={TICK_LABEL_INSET}
                y={row.y - 5}
                fontSize={10}
                fill="var(--chart-label, var(--muted-foreground))"
                className="tabular-nums"
              >
                {tickFormatter(row.absValue)}
              </text>
            )
          })
        : null}

      {pillText ? (
        <g aria-hidden>
          <rect
            x={pillX}
            y={pillY}
            width={pillWidth}
            height={PILL_HEIGHT}
            rx={PILL_HEIGHT / 2}
            fill="var(--surface-soft)"
            stroke="var(--border)"
            strokeWidth={1}
          />
          <text
            x={pillX + pillWidth / 2}
            y={pillY + PILL_HEIGHT / 2 + 3.5}
            textAnchor="middle"
            fontSize={PILL_FONT_SIZE}
            fill="var(--strong)"
            className="tabular-nums"
          >
            {pillText}
          </text>
        </g>
      ) : null}
    </>
  )
}

BaselineDeltaChrome.displayName = 'BaselineDeltaChrome'
