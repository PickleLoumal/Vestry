import { cn } from '@/lib/utils'
import type { ComponentPropsWithoutRef } from 'react'

type SettingsRowTitleProps = ComponentPropsWithoutRef<'h2'> & {
  as?: 'h2' | 'h3'
}

export function SettingsRowTitle({
  as: Component = 'h2',
  className,
  ...props
}: SettingsRowTitleProps) {
  return (
    <Component
      className={cn('text-sm font-medium tracking-[-0.02em] text-zinc-950', className)}
      {...props}
    />
  )
}
