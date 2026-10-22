import { cn } from '@/lib/utils'
import './skeleton.css'

function Skeleton({
  className,
  variant = 'pulse',
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { variant?: 'pulse' | 'shimmer' }) {
  return (
    <div
      aria-hidden="true"
      data-skeleton={variant}
      className={cn(
        'rounded-md bg-muted',
        variant === 'shimmer' ? 'skeleton-shimmer' : 'animate-pulse',
        className
      )}
      {...props}
    />
  )
}

export { Skeleton }
