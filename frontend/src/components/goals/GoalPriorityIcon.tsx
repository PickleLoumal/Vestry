import type { ReactNode } from 'react'
import type { GoalPriority } from './api'

export function GoalPriorityIcon({ priority }: { priority: GoalPriority }) {
  if (priority === 'none') {
    return (
      <svg className="size-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden>
        <title>No priority</title>
        <path d="M2.5 8h2M7 8h2M11.5 8h2" stroke="currentColor" strokeWidth="1.5" />
      </svg>
    )
  }

  if (priority === 'urgent') {
    return (
      <svg className="size-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden>
        <title>Urgent priority</title>
        <rect x="2" y="2" width="12" height="12" rx="2.5" fill="currentColor" />
        <path d="M8 4.75v4.5M8 11.35v.15" stroke="white" strokeWidth="1.5" />
      </svg>
    )
  }

  const activeBars = priority === 'high' ? 3 : priority === 'medium' ? 2 : 1
  return (
    <svg className="size-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden>
      <title>{`${priority} priority`}</title>
      {[
        { x: 2, y: 9, h: 5 },
        { x: 6.5, y: 6, h: 8 },
        { x: 11, y: 2, h: 12 },
      ].map((bar, index) => (
        <rect
          key={bar.x}
          x={bar.x}
          y={bar.y}
          width="3"
          height={bar.h}
          rx="1.2"
          fill="currentColor"
          opacity={index < activeBars ? 1 : 0.32}
        />
      ))}
    </svg>
  )
}

export const GOAL_PRIORITY_OPTIONS = [
  { value: 'none', label: 'No priority', icon: <GoalPriorityIcon priority="none" /> },
  { value: 'urgent', label: 'Urgent', icon: <GoalPriorityIcon priority="urgent" /> },
  { value: 'high', label: 'High', icon: <GoalPriorityIcon priority="high" /> },
  { value: 'medium', label: 'Medium', icon: <GoalPriorityIcon priority="medium" /> },
  { value: 'low', label: 'Low', icon: <GoalPriorityIcon priority="low" /> },
] satisfies Array<{ value: GoalPriority; label: string; icon: ReactNode }>
