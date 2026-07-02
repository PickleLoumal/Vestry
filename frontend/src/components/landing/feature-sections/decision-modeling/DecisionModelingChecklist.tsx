import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { DECISION_MODELING_CHECKS } from '../demo-data/decisionModeling'

export function DecisionModelingChecklist() {
  return (
    <ul className="space-y-2.5">
      {DECISION_MODELING_CHECKS.map((item) => (
        <li key={item} className="flex items-center gap-3 text-[14px] text-zinc-800">
          <HugeiconsIcon
            icon={Tick02Icon}
            size={16}
            strokeWidth={2.5}
            className="shrink-0 text-vestry-accent"
            aria-hidden
          />
          <span className="leading-none tracking-tight">{item}</span>
        </li>
      ))}
    </ul>
  )
}
