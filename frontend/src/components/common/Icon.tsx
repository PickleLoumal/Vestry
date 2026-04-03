import type { ReactNode } from 'react'

export interface IconProps {
  children: ReactNode
  size?: number
}

export function Icon({ children, size = 20 }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {children}
    </svg>
  )
}

export const Icons = {
  // SF Symbol: chart.bar (Rounded bars)
  Chart: <path d="M18 20V10 M12 20V4 M6 20v-6" strokeLinecap="round" strokeWidth="2" />,

  // SF Symbol: lock (Rounded body)
  Lock: (
    <path d="M17 10H7c-1.1 0-2 .9-2 2v7c0 1.1.9 2 2 2h10c1.1 0 2-.9 2-2v-7c0-1.1-.9-2-2-2zM12 15a1 1 0 1 0 0 2 1 1 0 0 0 0-2zM7 10V7a5 5 0 0 1 10 0v3" />
  ),

  // SF Symbol: brain (Simplified)
  Brain: (
    <path d="M9.5 2A2.5 2.5 0 0 1 12 4.5v15a2.5 2.5 0 0 1-4.96.44 2.5 2.5 0 0 1-2.96-3.08 3 3 0 0 1-.34-5.58 2.5 2.5 0 0 1 1.32-4.24 2.5 2.5 0 0 1 1.98-3A2.5 2.5 0 0 1 9.5 2Z M14.5 2A2.5 2.5 0 0 0 12 4.5v15a2.5 2.5 0 0 0 4.96.44 2.5 2.5 0 0 0 2.96-3.08 3 3 0 0 0 .34-5.58 2.5 2.5 0 0 0-1.32-4.24 2.5 2.5 0 0 0-1.98-3A2.5 2.5 0 0 0 14.5 2Z" />
  ),

  // SF Symbol: arrow.right (Simple)
  ArrowRight: <path d="M5 12h14 M12 5l7 7-7 7" strokeLinecap="round" strokeWidth="2" />,

  // SF Symbol: terminal (Rectangle with prompt)
  Terminal: <path d="M4 17l6-6-6-6 M12 19h8" strokeLinecap="round" strokeWidth="2" />,

  // SF Symbol: checkmark
  Check: <polyline points="20 6 9 17 4 12" strokeLinecap="round" strokeWidth="2" />,

  // Activity Pulse
  Activity: <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />,

  // CPU Chip
  Cpu: <rect x="4" y="4" width="16" height="16" rx="2" ry="2" />,

  // Globe
  Globe: <circle cx="12" cy="12" r="10" />,

  // Loader (Spinner)
  Loader: <path d="M21 12a9 9 0 1 1-6.219-8.56" />,
}
