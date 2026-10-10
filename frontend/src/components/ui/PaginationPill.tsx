import { cn } from '@/lib/utils'
import type { ComponentProps, ReactNode } from 'react'
import { Button } from './Button'

/** Shared pagination surface from the CSV review workspace. Pages are one-based. */
export function PaginationPill({
  page,
  totalPages,
  onPageChange,
  disabled = false,
  detail,
  className,
  ...props
}: {
  page: number
  totalPages: number
  onPageChange: (page: number) => void
  disabled?: boolean
  detail?: ReactNode
} & Omit<ComponentProps<'div'>, 'children'>) {
  const buttonClass =
    'h-7 rounded-full border-[0.5px] border-black/[0.08] bg-background px-2.5 text-[12px] text-strong shadow-none'
  return (
    <div
      className={cn(
        'flex items-center gap-1 rounded-full bg-background/95 p-1.5 pl-4 shadow-[0_1px_2px_rgba(0,0,0,calc(0.06*var(--shadow-strength))),0_10px_30px_-12px_rgba(0,0,0,calc(0.22*var(--shadow-strength)))] backdrop-blur-xl',
        className
      )}
      {...props}
    >
      <p className="mr-1 flex items-baseline gap-3 whitespace-nowrap text-[12px] font-medium tabular-nums text-strong">
        <span aria-label="Page">
          Page {page} of {totalPages}
        </span>
        {detail && <span className="text-subtle">{detail}</span>}
      </p>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={page <= 1 || disabled}
        onClick={() => onPageChange(Math.max(1, page - 1))}
        className={buttonClass}
      >
        Previous
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={page >= totalPages || disabled}
        onClick={() => onPageChange(Math.min(totalPages, page + 1))}
        className={buttonClass}
      >
        Next
      </Button>
    </div>
  )
}
