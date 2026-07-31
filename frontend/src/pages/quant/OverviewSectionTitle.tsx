import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export function OverviewSectionTitle({
  id,
  children,
  className,
}: {
  id?: string
  children: ReactNode
  className?: string
}) {
  return (
    <h2
      id={id}
      className={cn(
        'mb-3 pl-2 text-[16px] font-medium tracking-[-0.02em] text-zinc-950',
        className
      )}
    >
      {children}
    </h2>
  )
}
