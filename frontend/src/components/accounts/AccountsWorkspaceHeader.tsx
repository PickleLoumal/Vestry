import { NavigationIcon } from '@/components/icons/NavigationIcon'
import {
  Activity03Icon,
  BookOpen02Icon,
  Calendar03Icon,
  CreditCardChangeIcon,
  DashboardSpeed01Icon,
  File02Icon,
  FileImportIcon,
  Home03Icon,
  Layers01Icon,
  PencilEdit02Icon,
  PieChart03Icon,
  Target02Icon,
  Task01Icon,
  TransactionIcon,
  WalletCardsIcon,
  WalletDone02Icon,
} from '@hugeicons/core-free-icons'
import { ChevronRightIcon } from '@radix-ui/react-icons'
import type { ComponentProps, ReactNode } from 'react'
import { Link } from 'react-router'

import { cn } from '@/lib/utils'

type HeaderIcon = ComponentProps<typeof NavigationIcon>['icon']

interface BreadcrumbItem {
  label: string
  to?: string
  onClick?: () => void
  icon?: HeaderIcon
  iconNode?: ReactNode
  trailing?: ReactNode
}

interface AccountsWorkspaceHeaderProps {
  breadcrumbs: BreadcrumbItem[]
  actions?: ReactNode
  className?: string
}

const WORKSPACE_HEADER_ICONS: Array<{ label: string; icon: HeaderIcon }> = [
  { label: 'Agent Reports', icon: Task01Icon },
  { label: 'Accounts', icon: WalletCardsIcon },
  { label: 'Budgeting', icon: DashboardSpeed01Icon },
  { label: 'Categories', icon: Layers01Icon },
  { label: 'CSV imports', icon: FileImportIcon },
  { label: 'Goals', icon: Target02Icon },
  { label: 'Installments', icon: CreditCardChangeIcon },
  { label: 'Memory', icon: BookOpen02Icon },
  { label: 'Overview', icon: Home03Icon },
  { label: 'Portfolio Analysis', icon: PieChart03Icon },
  { label: 'Risk Metrics', icon: Activity03Icon },
  { label: 'Savings', icon: WalletDone02Icon },
  { label: 'Skills', icon: File02Icon },
  { label: 'Subscriptions', icon: Calendar03Icon },
  { label: 'Transactions', icon: TransactionIcon },
  { label: 'Ask Vestry', icon: PencilEdit02Icon },
]

const INTERACTIVE_BREADCRUMB_CLASS =
  'electron-no-drag flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 font-medium tracking-[-0.08px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong'

function BreadcrumbControl({
  item,
  isLast,
  children,
}: {
  item: BreadcrumbItem
  isLast: boolean
  children: ReactNode
}) {
  if (item.to && !isLast) {
    return (
      <Link to={item.to} className={INTERACTIVE_BREADCRUMB_CLASS}>
        {children}
      </Link>
    )
  }
  if (item.onClick && !isLast) {
    return (
      <button type="button" onClick={item.onClick} className={INTERACTIVE_BREADCRUMB_CLASS}>
        {children}
      </button>
    )
  }
  return (
    <span
      className={cn(
        'flex cursor-default items-center gap-1.5 rounded-md px-2 py-1 font-medium tracking-[-0.08px] transition-colors hover:bg-muted',
        isLast ? 'text-foreground' : 'text-muted-foreground hover:text-foreground',
        item.trailing && 'pr-0'
      )}
    >
      {children}
    </span>
  )
}

export function AccountsWorkspaceHeader({
  breadcrumbs,
  actions,
  className,
}: AccountsWorkspaceHeaderProps) {
  const firstLabel = breadcrumbs[0]?.label
  const firstIcon =
    breadcrumbs[0]?.icon ?? WORKSPACE_HEADER_ICONS.find((item) => item.label === firstLabel)?.icon

  return (
    <div
      className={cn(
        'electron-drag-region z-10 flex h-[45px] shrink-0 select-none items-center justify-between bg-background/95 py-0 pr-4 pl-3 backdrop-blur supports-[backdrop-filter]:bg-background/60',
        className
      )}
      data-electron-drag-region
    >
      <div className="flex min-w-0 items-center gap-2">
        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1 text-[13px]">
          {breadcrumbs.map((item, index) => {
            const isLast = index === breadcrumbs.length - 1
            const isFirst = index === 0

            const content = (
              <>
                {!item.onClick
                  ? (item.iconNode ??
                    (isFirst && firstIcon ? (
                      <NavigationIcon
                        icon={firstIcon}
                        size={15}
                        strokeWidth={1.6}
                        className="shrink-0"
                        aria-hidden
                      />
                    ) : null))
                  : null}
                <span className={cn('truncate', item.label === 'Accounts' && 'vestry-type-normal')}>
                  {item.label}
                </span>
              </>
            )

            return (
              <div
                key={`${item.label}-${index}`}
                className={cn('flex min-w-0 items-center', item.trailing ? 'gap-0.5' : 'gap-1')}
              >
                <BreadcrumbControl item={item} isLast={isLast}>
                  {content}
                </BreadcrumbControl>
                {item.trailing ? (
                  <span className="electron-no-drag flex shrink-0 items-center">
                    {item.trailing}
                  </span>
                ) : null}
                {!isLast ? (
                  <ChevronRightIcon className="size-3 shrink-0 text-subtle" aria-hidden />
                ) : null}
              </div>
            )
          })}
        </nav>
      </div>
      {actions ? <div className="flex h-full shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  )
}
