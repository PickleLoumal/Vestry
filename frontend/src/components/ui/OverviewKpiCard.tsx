import { VestryIcon } from '@/components/icons/VestryIcon'
import { KPI_ICON_MIGRATION } from '@/components/icons/kpiIconMigration'
import type { VestryIconName } from '@/components/icons/vestryIconCatalog'
import { cn } from '@/lib/utils'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { MetricCard, type MetricCardProps } from './MetricCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from './overviewCardSurface'

export const OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME =
  '[--vestry-type-money-line-height:24px] [--vestry-type-money-size:22px] [--vestry-type-money-weight:var(--font-weight-normal)]'

export const OVERVIEW_KPI_GRID_CLASS_NAME = cn(
  'grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-4',
  OVERVIEW_KPI_TYPOGRAPHY_CLASS_NAME
)

export function OverviewKpiValueRow({
  value,
  change,
  valueClassName,
  changeClassName,
}: {
  value: ReactNode
  change?: ReactNode
  valueClassName?: string
  changeClassName?: string
}) {
  return (
    <div className="flex min-h-7 min-w-0 items-center gap-3">
      <div
        className={cn('vestry-type-money min-w-0 flex-1 truncate text-foreground', valueClassName)}
      >
        {value}
      </div>
      {change != null ? (
        <div
          className={cn(
            'ml-auto flex min-h-4 shrink-0 items-center gap-x-1 whitespace-nowrap text-[11px] font-normal',
            changeClassName
          )}
        >
          {change}
        </div>
      ) : null}
    </div>
  )
}

export function OverviewKpiCard({
  label,
  titleIcon,
  className,
  labelClassName,
  contentClassName,
  children,
  ...props
}: Omit<MetricCardProps, 'layout' | 'padding'> & { titleIcon?: IconSvgElement | VestryIconName }) {
  const vestryIcon =
    typeof titleIcon === 'string' ? titleIcon : titleIcon && KPI_ICON_MIGRATION.get(titleIcon)
  const title =
    titleIcon && label ? (
      <span className="flex min-w-0 items-center gap-1.5">
        {vestryIcon ? (
          <VestryIcon
            name={vestryIcon}
            classicIcon={typeof titleIcon === 'string' ? undefined : titleIcon}
            size={13}
            mode="multicolor"
            className="size-[13px] shrink-0"
            style={{ scale: 1.2 }}
          />
        ) : (
          <HugeiconsIcon
            icon={titleIcon as IconSvgElement}
            size={13}
            strokeWidth={1.7}
            className="size-[13px] shrink-0 text-subtle"
            aria-hidden
          />
        )}
        <span className="truncate">{label}</span>
      </span>
    ) : (
      label
    )

  return (
    <MetricCard
      layout="kpi"
      padding="md"
      label={title}
      labelClassName={cn('vestry-type-small quant-overview-title', labelClassName)}
      contentClassName={cn('!h-auto pt-3 pb-2', contentClassName)}
      className={cn(
        'relative h-full font-normal [--vestry-type-money-weight:var(--font-weight-normal)] [--vestry-type-small-weight:var(--font-weight-normal)]',
        OVERVIEW_OUTER_CARD_SHADOW_CLASS,
        className
      )}
      {...props}
    >
      {children}
    </MetricCard>
  )
}
