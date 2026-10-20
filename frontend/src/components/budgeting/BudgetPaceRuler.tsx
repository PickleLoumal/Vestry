import type { BudgetHealth } from '@/shared/api/budgetPlan'
import type { CSSProperties } from 'react'
import { getBudgetHealthColor } from './BudgetHealthStatus'
import type { BudgetPaceRulerGeometry } from './budgetPaceRulerGeometry'
import './budget-pace-ruler.css'

/** Static budget progress using the same server-owned health colors as its status badge. */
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
  const actualX = geometry.position(Math.min(1, actual))
  const fillWidth = Math.max(0, actualX - 5.5)
  const paceIndex = geometry.markerIndex(paceRatio)
  const projectedIndex = geometry.markerIndex(projectedRatio)
  const markerClass = (index: number) =>
    index === projectedIndex ? 'budget-pace-ruler-projected' : 'budget-pace-ruler-pace'
  return (
    <div
      className="budget-pace-ruler-visual"
      aria-hidden="true"
      style={{ '--budget-pace-fill': getBudgetHealthColor(health) } as CSSProperties}
    >
      {actual > 0 && fillWidth > 0 && (
        <div className="budget-pace-ruler-fill" style={{ width: fillWidth }} />
      )}
      <svg width="100%" height="53" className="budget-pace-ruler-art" aria-hidden="true">
        {geometry.remainingTicks.map((x) => (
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
          x={geometry.endX}
          y="0"
          width={geometry.tickWidth}
          height="53"
          rx={geometry.tickWidth / 2}
          className="budget-pace-ruler-end"
        />
        {(paceIndex === geometry.ticks.length || projectedIndex === geometry.ticks.length) && (
          <rect
            x={geometry.endX}
            y="0"
            width={geometry.tickWidth}
            height="53"
            rx={geometry.tickWidth / 2}
            className={markerClass(geometry.ticks.length)}
            data-over-budget={
              (projectedIndex === geometry.ticks.length && projectedOverBudget) || undefined
            }
          />
        )}
        <svg x={actualX} width="1" height="53" overflow="visible" aria-hidden="true">
          <path d="M0 17.5V52" className="budget-pace-ruler-needle" />
        </svg>
      </svg>
      <span className="budget-pace-ruler-limit">100%</span>
    </div>
  )
}
