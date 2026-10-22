import type { BudgetHealth } from '@/shared/api/budgetPlan'
import type { CSSProperties } from 'react'
import { getBudgetHealthColor, isBudgetCritical } from './BudgetHealthStatus'
import type { BudgetPaceRulerGeometry } from './budgetPaceRulerGeometry'
import './budget-pace-ruler.css'

/** Budget-relative progress with separate actual, expected and projected positions. */
export function BudgetPaceRuler({
  ratio,
  paceRatio,
  projectedRatio,
  projectedOverBudget,
  geometry,
  health,
}: {
  ratio: number
  paceRatio: number | null
  projectedRatio: number | null
  projectedOverBudget: boolean
  geometry: BudgetPaceRulerGeometry
  health?: BudgetHealth
}) {
  const actual = Number.isFinite(ratio) ? Math.max(0, ratio) : 0
  const actualX = geometry.position(actual)
  const fillWidth = actual > 0 ? Math.max(0, actualX - geometry.tickWidth / 2) : 0
  const budgetX = geometry.position(1) - geometry.tickWidth / 2
  const critical = isBudgetCritical(health) || actual > 1
  const paceIndex = geometry.markerIndex(paceRatio)
  const projectedIndex = geometry.markerIndex(projectedRatio)
  const markerCenters = [
    budgetX + geometry.tickWidth / 2,
    geometry.markerCenter(paceRatio),
    geometry.markerCenter(projectedRatio),
  ].filter((x): x is number => x != null)
  const markerGap = geometry.tickWidth / 2 + 5
  const gaps = markerCenters
    .map((x) => [Math.max(0, x - markerGap), x + markerGap])
    .sort((a, b) => a[0] - b[0])
    .reduce<number[][]>((merged, gap) => {
      const previous = merged.at(-1)
      if (previous && gap[0] <= previous[1]) previous[1] = Math.max(previous[1], gap[1])
      else merged.push(gap)
      return merged
    }, [])
  const fillSegments: { left: number; width: number }[] = []
  let cursor = 0
  for (const [start, end] of gaps) {
    const segmentEnd = Math.min(start, fillWidth)
    if (segmentEnd > cursor) fillSegments.push({ left: cursor, width: segmentEnd - cursor })
    cursor = Math.max(cursor, end)
  }
  if (fillWidth > cursor) fillSegments.push({ left: cursor, width: fillWidth - cursor })
  const markerClass = (index: number) =>
    index === projectedIndex ? 'budget-pace-ruler-projected' : 'budget-pace-ruler-pace'
  return (
    <div
      className="budget-pace-ruler-visual"
      data-critical={critical || undefined}
      aria-hidden="true"
      style={
        {
          '--budget-pace-fill': critical ? '#c53030' : getBudgetHealthColor(health),
        } as CSSProperties
      }
    >
      {fillSegments.map((segment) => (
        <div
          key={segment.left}
          className={
            actual > 1 && segment.left > budgetX
              ? 'budget-pace-ruler-overrun'
              : 'budget-pace-ruler-fill'
          }
          style={segment}
        />
      ))}
      <svg width="100%" height="53" className="budget-pace-ruler-art" aria-hidden="true">
        {geometry.remainingTicks
          .filter((x) =>
            markerCenters.every(
              (center) => Math.abs(x + geometry.tickWidth / 2 - center) >= markerGap
            )
          )
          .map((x) => (
            <rect
              key={x}
              x={x}
              y="32"
              width={geometry.tickWidth}
              height="21"
              rx={geometry.tickWidth / 2}
              className="budget-pace-ruler-tick"
            />
          ))}
        {geometry.ticks.map((x, index) =>
          index === paceIndex || index === projectedIndex ? (
            <rect
              key={x}
              x={x}
              y="32"
              width={geometry.tickWidth}
              height="21"
              rx={geometry.tickWidth / 2}
              className={markerClass(index)}
              data-over-budget={(index === projectedIndex && projectedOverBudget) || undefined}
            />
          ) : null
        )}
        <rect
          x={budgetX}
          y="0"
          width={geometry.tickWidth}
          height="53"
          rx={geometry.tickWidth / 2}
          className={
            projectedOverBudget || actual > 1
              ? 'budget-pace-ruler-budget-over'
              : 'budget-pace-ruler-end'
          }
        />
        {(paceIndex === geometry.ticks.length || projectedIndex === geometry.ticks.length) && (
          <rect
            x={geometry.endX}
            y="32"
            width={geometry.tickWidth}
            height="21"
            rx={geometry.tickWidth / 2}
            className={markerClass(geometry.ticks.length)}
            data-over-budget={
              (projectedIndex === geometry.ticks.length && projectedOverBudget) || undefined
            }
          />
        )}
      </svg>
      <span className="budget-pace-ruler-limit" style={{ left: Math.max(48, budgetX - 10) }}>
        100%
      </span>
    </div>
  )
}
