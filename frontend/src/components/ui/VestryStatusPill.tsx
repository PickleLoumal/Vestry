import { Badge, type BadgeProps } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export type VestryStatusPillTone = 'muted' | 'warning' | 'info'

export interface VestryStatusPillProps extends Omit<BadgeProps, 'size' | 'variant'> {
  icon?: ReactNode
  tone?: VestryStatusPillTone
}

/** Canonical compact status treatment with an optional leading icon. */
export function VestryStatusPill({
  icon,
  tone = 'muted',
  children,
  className,
  ...props
}: VestryStatusPillProps) {
  return (
    <Badge
      variant={tone}
      size="sm"
      className={cn(
        'h-6 gap-1.5 px-2.5 font-normal',
        tone === 'muted' && 'text-secondary-text',
        className
      )}
      {...props}
    >
      {icon}
      {children}
    </Badge>
  )
}
