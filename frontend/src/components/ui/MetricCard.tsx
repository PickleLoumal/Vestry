import type * as React from 'react'

import { cn } from '@/lib/utils'

const metricCardClassName =
  'min-w-0 overflow-hidden rounded-[18px] bg-white text-left shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_1px_2px_-1px_rgba(0,0,0,0.035),0_8px_18px_-16px_rgba(0,0,0,0.18)]'

const metricCardHeaderClassName =
  'flex h-6 w-full shrink-0 items-start justify-between gap-3 px-4 pt-2.5 text-xs font-normal text-muted-foreground'

export interface MetricCardProps extends Omit<React.HTMLAttributes<HTMLDivElement>, 'title'> {
  as?: 'div' | 'section'
  layout?: 'default' | 'kpi' | 'compact-kpi'
  label?: React.ReactNode
  meta?: React.ReactNode
  headerEnd?: React.ReactNode
  headerClassName?: string
  labelClassName?: string
  contentClassName?: string
}

export function MetricCard({
  as = 'div',
  layout = 'default',
  label,
  meta,
  headerEnd,
  headerClassName,
  labelClassName,
  contentClassName,
  className,
  children,
  ...props
}: MetricCardProps) {
  const trailing = headerEnd ?? meta
  const isKpi = layout === 'kpi' || layout === 'compact-kpi'
  const content = (
    <>
      {label || trailing ? (
        <div className={cn(metricCardHeaderClassName, isKpi && 'px-3', headerClassName)}>
          {label ? (
            <span className={cn('min-w-0 truncate', labelClassName)}>{label}</span>
          ) : (
            <span aria-hidden />
          )}
          {trailing ? <span className="shrink-0">{trailing}</span> : null}
        </div>
      ) : null}
      <div
        className={cn(
          'min-w-0 p-4',
          label || trailing ? 'pt-0' : null,
          layout === 'kpi' && 'flex h-[94px] flex-col justify-between p-3',
          layout === 'compact-kpi' && 'flex h-auto flex-col justify-between p-3',
          contentClassName
        )}
      >
        {children}
      </div>
    </>
  )

  if (as === 'section') {
    return (
      <section
        className={cn(
          metricCardClassName,
          layout === 'compact-kpi' && 'vestry-card-compact-kpi',
          className
        )}
        {...props}
      >
        {content}
      </section>
    )
  }

  return (
    <div
      className={cn(
        metricCardClassName,
        layout === 'compact-kpi' && 'vestry-card-compact-kpi',
        className
      )}
      {...props}
    >
      {content}
    </div>
  )
}
