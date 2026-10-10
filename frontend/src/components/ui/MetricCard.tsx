import type * as React from 'react'

import { cn } from '@/lib/utils'

const metricCardClassName =
  'min-w-0 overflow-hidden rounded-[18px] bg-card text-left shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.025),0_1px_2px_-1px_rgba(0,0,0,calc(0.035*var(--shadow-strength))),0_8px_18px_-16px_rgba(0,0,0,calc(0.18*var(--shadow-strength)))]'

const metricCardHeaderClassName =
  'flex h-6 w-full shrink-0 items-start justify-between gap-3 px-4 pt-2.5 text-xs font-normal text-muted-foreground'

const metricCardPaddingClassNames = {
  default: {
    header: '',
    content: '',
    contentWithHeader: '',
  },
  md: {
    header: 'h-8 px-4 pt-4',
    content: 'p-4',
    contentWithHeader: 'pt-0',
  },
} as const

export interface MetricCardProps extends Omit<React.HTMLAttributes<HTMLDivElement>, 'title'> {
  as?: 'div' | 'section'
  layout?: 'default' | 'kpi' | 'compact-kpi'
  padding?: 'default' | 'md'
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
  padding = 'default',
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
  const hasHeader = Boolean(label || trailing)
  const paddingClassNames = metricCardPaddingClassNames[padding]
  const Component = as
  const content = (
    <>
      {hasHeader ? (
        <div
          className={cn(
            metricCardHeaderClassName,
            isKpi && 'px-3',
            paddingClassNames.header,
            headerClassName
          )}
        >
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
          hasHeader ? 'pt-0' : null,
          layout === 'kpi' && 'flex h-[94px] flex-col justify-between p-3',
          layout === 'compact-kpi' && 'flex h-auto flex-col justify-between p-3',
          paddingClassNames.content,
          hasHeader && paddingClassNames.contentWithHeader,
          contentClassName
        )}
      >
        {children}
      </div>
    </>
  )

  return (
    <Component
      className={cn(
        metricCardClassName,
        layout === 'compact-kpi' && 'vestry-card-compact-kpi',
        className
      )}
      {...props}
    >
      {content}
    </Component>
  )
}
