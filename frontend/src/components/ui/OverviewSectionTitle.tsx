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
        'vestry-type-normal mb-3 pl-2 font-sans tracking-[var(--vestry-type-title-tracking)] text-foreground',
        className
      )}
    >
      {children}
    </h2>
  )
}
