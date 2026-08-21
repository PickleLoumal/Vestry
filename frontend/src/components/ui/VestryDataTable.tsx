import { cn } from '@/lib/utils'
import type { ComponentPropsWithoutRef } from 'react'

type VestryDataTableProps = ComponentPropsWithoutRef<'table'> & {
  shellClassName?: string
}

/**
 * Canonical compact data table used by dense, user-facing result surfaces.
 * The shell owns the border, radius and background so consumers never stack
 * a second result card around the table.
 */
export function VestryDataTable({
  className,
  shellClassName,
  children,
  ...props
}: VestryDataTableProps) {
  return (
    <div className={cn('vestry-data-table-shell', shellClassName)}>
      <table className={cn('vestry-data-table', className)} {...props}>
        {children}
      </table>
    </div>
  )
}
