import type { ReactNode } from 'react'
import { cn } from '../../lib/utils'

export interface BadgeProps {
  children: ReactNode
  dark?: boolean
  className?: string
}

export function Badge({ children, dark = false, className }: BadgeProps) {
  return (
    <div className={cn(
      'inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-[10px] font-mono uppercase tracking-widest backdrop-blur-sm',
      dark 
        ? 'border border-white/10 bg-white/5 text-white/70' 
        : 'border border-brown-900/10 bg-brown-900/5 text-brown-800',
      className
    )}>
      <span className={cn(
        'w-1.5 h-1.5 rounded-full',
        dark ? 'bg-white/50' : 'bg-brown-600'
      )}></span>
      {children}
    </div>
  )
}

