import { ChevronRightIcon, TokensIcon } from '@radix-ui/react-icons'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { cn } from '@/lib/utils'

interface BreadcrumbItem {
  label: string
  to?: string
}

interface AccountsWorkspaceHeaderProps {
  breadcrumbs: BreadcrumbItem[]
  actions?: ReactNode
  className?: string
}

export function AccountsWorkspaceHeader({
  breadcrumbs,
  actions,
  className,
}: AccountsWorkspaceHeaderProps) {
  return (
    <div
      className={cn(
        'z-10 flex shrink-0 select-none items-center justify-between border-b-[0.5px] border-border bg-white/95 px-3 py-2 backdrop-blur supports-[backdrop-filter]:bg-white/60',
        className
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1 text-[13px]">
          {breadcrumbs.map((item, index) => {
            const isLast = index === breadcrumbs.length - 1
            const isFirst = index === 0

            const content = (
              <>
                {isFirst && <TokensIcon className="size-[14px] shrink-0" aria-hidden />}
                <span className="truncate">{item.label}</span>
              </>
            )

            return (
              <div key={`${item.label}-${index}`} className="flex min-w-0 items-center gap-1">
                {item.to && !isLast ? (
                  <Link
                    to={item.to}
                    className="flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 font-medium tracking-[-0.08px] text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
                  >
                    {content}
                  </Link>
                ) : (
                  <span
                    className={cn(
                      'flex cursor-default items-center gap-1.5 rounded-md px-2 py-1 font-medium tracking-[-0.08px] transition-colors hover:bg-zinc-100',
                      isLast ? 'text-zinc-900' : 'text-zinc-500 hover:text-zinc-900'
                    )}
                  >
                    {content}
                  </span>
                )}
                {!isLast ? (
                  <ChevronRightIcon className="size-3 shrink-0 text-zinc-400" aria-hidden />
                ) : null}
              </div>
            )
          })}
        </nav>
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  )
}
