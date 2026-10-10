import { type VariantProps, cva } from 'class-variance-authority'
import type * as React from 'react'

import { cn } from '@/lib/utils'

const badgeVariants = cva(
  'inline-flex items-center rounded-full border transition-colors focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2',
  {
    variants: {
      variant: {
        default: 'border-transparent bg-primary text-primary-foreground hover:bg-primary/80',
        secondary:
          'border-transparent bg-secondary text-secondary-foreground hover:bg-secondary/80',
        destructive:
          'border-transparent bg-destructive text-destructive-foreground hover:bg-destructive/80',
        outline: 'border-border bg-transparent text-foreground',
        /** Warm pending / attention (e.g. proposal awaiting review) */
        warning:
          'border-transparent bg-amber-soft text-amber-ink hover:bg-amber-soft/90',
        /** Informational attention state */
        info: 'border-transparent bg-blue-soft text-blue-ink hover:bg-blue-soft/90',
        /** Low-emphasis terminal state */
        muted:
          'border-transparent bg-muted/60 text-muted-foreground hover:bg-muted/50',
        /** Stronger neutral emphasis (e.g. partially approved) */
        partial:
          'border-transparent bg-muted text-foreground hover:bg-muted/80',
      },
      size: {
        default: 'px-2.5 py-0.5 text-xs font-semibold',
        sm: 'px-2 py-0.5 text-[11px] font-medium',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  }
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, size, ...props }: BadgeProps) {
  return <div className={cn(badgeVariants({ variant, size }), className)} {...props} />
}

export { Badge, badgeVariants }
