import type { ReactNode } from 'react'

interface IconProps {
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
  Chart: <path d="M3 3v18h18 M18 17V9 M13 17V5 M8 17v-3"/>,
  Lock: <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>,
  Brain: <><path d="M9.5 2A2.5 2.5 0 0 1 12 4.5v15a2.5 2.5 0 0 1-4.96.44 2.5 2.5 0 0 1-2.96-3.08 3 3 0 0 1-.34-5.58 2.5 2.5 0 0 1 1.32-4.24 2.5 2.5 0 0 1 1.98-3A2.5 2.5 0 0 1 9.5 2Z" /><path d="M14.5 2A2.5 2.5 0 0 0 12 4.5v15a2.5 2.5 0 0 0 4.96.44 2.5 2.5 0 0 0 2.96-3.08 3 3 0 0 0 .34-5.58 2.5 2.5 0 0 0-1.32-4.24 2.5 2.5 0 0 0-1.98-3A2.5 2.5 0 0 0 14.5 2Z" /></>,
  ArrowRight: <path d="M5 12h14 M12 5l7 7-7 7"/>,
  Terminal: <path d="M4 17l6-6-6-6 M12 19h8"/>,
  Check: <polyline points="20 6 9 17 4 12"/>
}

