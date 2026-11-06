import { useId } from 'react'
import { Layer, Rectangle, ResponsiveContainer, Sankey } from 'recharts'

import { splitMoneyDisplayValue } from '@/components/common/MoneyParts'
import { formatCurrency } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import type { BudgetPlanAllocationRow } from './index'

type BudgetAllocationSankeyProps = {
  rows: BudgetPlanAllocationRow[]
  total: number | null
  currency: string
  bufferAmount?: number | null
  sourceLabel?: string
  palette?: BudgetAllocationPaletteName
}

type BudgetAllocationPalette = {
  flow: readonly string[]
  other: string
}

export const BUDGET_ALLOCATION_COLOR_PALETTES = {
  earth: {
    flow: [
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
    ],
    other: '#969696CC',
  },
  classic: {
    flow: [
      '#b9c9de',
      '#d8c6bc',
      '#c2d4be',
      '#d7c1d7',
      '#bdd4d9',
      '#ddcda9',
      '#d8bdca',
      '#c7c9d8',
      '#d4bdb8',
      '#bfc8aa',
      '#c3b8d6',
      '#d2c2a3',
    ],
    other: '#c8c8ce',
  },
} satisfies Record<string, BudgetAllocationPalette>

export type BudgetAllocationPaletteName = keyof typeof BUDGET_ALLOCATION_COLOR_PALETTES

const DEFAULT_BUDGET_ALLOCATION_PALETTE: BudgetAllocationPaletteName = 'earth'

const MAX_TARGETS = 6
const MIN_TARGET_LABEL_HEIGHT = 16

const renderSankeyMoneyTspans = (amount: number, currency: string, firstDx?: number) => {
  const display = formatCurrency(amount, currency, currencyMoneyOptions(currency))
  const parts = splitMoneyDisplayValue(display)
  if (!parts) return display

  return (
    <>
      <tspan className="fill-muted-foreground tabular-nums" dx={firstDx}>
        {parts.sign}
        {parts.integer}
      </tspan>
      {parts.fraction ? (
        <tspan className="fill-muted-foreground tabular-nums" fontSize="0.78em">
          {parts.fraction}
        </tspan>
      ) : null}
      {parts.currency ? (
        <tspan className="fill-muted-foreground tabular-nums" fontSize="0.78em" fontWeight={400}>
          {' '}
          {parts.currency}
        </tspan>
      ) : null}
    </>
  )
}

const rankedTargets = (rows: BudgetPlanAllocationRow[]) => {
  const nonZero = rows.filter((r) => r.amount > 0).sort((a, b) => b.amount - a.amount)
  const head = nonZero.slice(0, MAX_TARGETS)
  const otherTotal = nonZero.slice(MAX_TARGETS).reduce((sum, r) => sum + r.amount, 0)
  return { head, otherTotal }
}

/** Single source of truth for per-category colors, shared with table swatches and strip charts. */
export const budgetAllocationColorByKey = (
  rows: BudgetPlanAllocationRow[],
  paletteName: BudgetAllocationPaletteName = DEFAULT_BUDGET_ALLOCATION_PALETTE
): ReadonlyMap<string, string> => {
  const palette = BUDGET_ALLOCATION_COLOR_PALETTES[paletteName]
  const colorRows = [...rows].sort(
    (a, b) => Number(a.amount === 0) - Number(b.amount === 0) || b.amount - a.amount
  )
  return new Map(colorRows.map((r, i) => [r.key, palette.flow[i % palette.flow.length]]))
}

type SankeyDatum = {
  nodes: { name: string }[]
  links: { source: number; target: number; value: number }[]
}

const BUFFER_TINT = 'var(--progress-track)'

export const buildBudgetAllocationSankeyData = (
  rows: BudgetPlanAllocationRow[],
  bufferAmount: number | null = null,
  paletteName: BudgetAllocationPaletteName = DEFAULT_BUDGET_ALLOCATION_PALETTE
): { data: SankeyDatum; tints: string[] } => {
  const { head, otherTotal } = rankedTargets(rows)
  const palette = BUDGET_ALLOCATION_COLOR_PALETTES[paletteName]

  const targets = [
    ...head.map((r, i) => ({
      name: r.label,
      value: r.amount,
      color: palette.flow[i % palette.flow.length],
    })),
    ...(otherTotal > 0 ? [{ name: 'Other', value: otherTotal, color: palette.other }] : []),
    ...(bufferAmount !== null && bufferAmount > 0
      ? [{ name: 'Buffer', value: bufferAmount, color: BUFFER_TINT }]
      : []),
  ]

  const nodes = [{ name: 'Budget' }, ...targets.map((t) => ({ name: t.name }))]
  const links = targets.map((t, i) => ({ source: 0, target: i + 1, value: t.value }))
  const tints = targets.map((t) => t.color)
  return { data: { nodes, links }, tints }
}

export const BudgetAllocationSankey = ({
  rows,
  total,
  currency,
  bufferAmount = null,
  sourceLabel = 'Budget',
  palette = DEFAULT_BUDGET_ALLOCATION_PALETTE,
}: BudgetAllocationSankeyProps) => {
  const gradientId = useId().replace(/:/g, '')
  const { data, tints } = buildBudgetAllocationSankeyData(rows, bufferAmount, palette)

  // Need at least two flows for a meaningful diagram.
  if (data.links.length < 2) {
    return null
  }

  const sourceTotal = total ?? data.links.reduce((sum, link) => sum + link.value, 0)

  return (
    <div className="w-full select-none">
      <ResponsiveContainer width="100%" height={232} debounce={80}>
        <Sankey
          data={data}
          nodePadding={18}
          nodeWidth={4}
          iterations={32}
          sort={false}
          margin={{ top: 10, right: 6, bottom: 10, left: 6 }}
          link={<SankeyLink gradientId={gradientId} tints={tints} totalLinks={data.links.length} />}
          node={
            <SankeyNode
              tints={tints}
              currency={currency}
              sourceLabel={sourceLabel}
              sourceTotal={sourceTotal}
            />
          }
        >
          <defs>
            {tints.map((tint, i) => (
              <linearGradient
                key={tint + String(i)}
                id={`${gradientId}-${i}`}
                x1="0"
                y1="0"
                x2="1"
                y2="0"
              >
                <stop offset="0%" stopColor={tint} stopOpacity={0.14} />
                <stop offset="100%" stopColor={tint} stopOpacity={0.48} />
              </linearGradient>
            ))}
          </defs>
        </Sankey>
      </ResponsiveContainer>
    </div>
  )
}

type SankeyLinkProps = {
  gradientId: string
  tints: string[]
  totalLinks: number
  // injected by recharts
  sourceX?: number
  targetX?: number
  sourceY?: number
  targetY?: number
  sourceControlX?: number
  targetControlX?: number
  linkWidth?: number
  index?: number
}

const SankeyLink = ({
  gradientId,
  tints,
  sourceX = 0,
  targetX = 0,
  sourceY = 0,
  targetY = 0,
  sourceControlX = 0,
  targetControlX = 0,
  linkWidth = 0,
  index = 0,
}: SankeyLinkProps) => {
  const tintIndex = index % tints.length
  // Inset both ends so a small gap sits between the node bars and the ribbon.
  const NODE_GAP = 5
  const startX = sourceX + NODE_GAP
  const endX = targetX - NODE_GAP
  return (
    <path
      d={`M${startX},${sourceY}C${sourceControlX},${sourceY} ${targetControlX},${targetY} ${endX},${targetY}`}
      fill="none"
      stroke={`url(#${gradientId}-${tintIndex})`}
      strokeWidth={Math.max(1, linkWidth)}
      strokeOpacity={1}
    />
  )
}

type SankeyNodeProps = {
  tints: string[]
  currency: string
  sourceLabel: string
  sourceTotal: number
  // injected by recharts
  x?: number
  y?: number
  width?: number
  height?: number
  index?: number
  payload?: { name: string; value: number }
}

const SankeyNode = ({
  tints,
  currency,
  sourceLabel,
  sourceTotal,
  x = 0,
  y = 0,
  width = 0,
  height = 0,
  index = 0,
  payload,
}: SankeyNodeProps) => {
  const isSource = index === 0
  const name = payload?.name ?? ''
  const value = isSource ? sourceTotal : (payload?.value ?? 0)
  const tint = isSource ? '#d4d4d8' : tints[(index - 1) % tints.length]

  if (isSource) {
    // Source label sits inside, just right of the left node, stacked name over total.
    return (
      <Layer>
        <Rectangle
          x={x}
          y={y}
          width={width}
          height={height}
          radius={4}
          fill={tint}
          fillOpacity={0.9}
        />
        <text
          x={x + width + 12}
          y={y + height / 2 - 7}
          textAnchor="start"
          dominantBaseline="central"
          className="fill-muted-foreground"
          fontSize={12}
          fontWeight={500}
        >
          {sourceLabel}
        </text>
        <text
          x={x + width + 12}
          y={y + height / 2 + 10}
          textAnchor="start"
          dominantBaseline="central"
          className="fill-subtle tabular-nums"
          fontSize={11}
        >
          {renderSankeyMoneyTspans(value, currency)}
        </text>
      </Layer>
    )
  }

  // Target label sits inside, right-aligned just left of the right node, name and
  // amount on a single line (name first, amount trailing in a lighter tone).
  if (height < MIN_TARGET_LABEL_HEIGHT) {
    return (
      <Layer>
        <Rectangle
          x={x}
          y={y}
          width={width}
          height={height}
          radius={4}
          fill={tint}
          fillOpacity={0.95}
        />
      </Layer>
    )
  }

  return (
    <Layer>
      <Rectangle
        x={x}
        y={y}
        width={width}
        height={height}
        radius={4}
        fill={tint}
        fillOpacity={0.95}
      />
      <text x={x - 12} y={y + height / 2} textAnchor="end" dominantBaseline="central" fontSize={12}>
        <tspan className="fill-secondary-text" fontWeight={500}>
          {name}
        </tspan>
        {renderSankeyMoneyTspans(value, currency, 8)}
      </text>
    </Layer>
  )
}
