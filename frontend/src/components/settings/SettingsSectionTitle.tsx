import { cn } from '@/lib/utils'
import type { ComponentPropsWithoutRef } from 'react'

export function SettingsSectionTitle({
  children,
  className,
  ...props
}: ComponentPropsWithoutRef<'h2'>) {
  return (
    <h2
      {...props}
      className={cn(
        'vestry-type-title [--vestry-type-title-weight:500] text-foreground',
        className
      )}
    >
      {children}
    </h2>
  )
}
