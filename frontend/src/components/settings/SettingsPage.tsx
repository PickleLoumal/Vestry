import { useNavigationScroll } from '@/components/layout/NavigationState'
import { WorkspacePageTitle } from '@/components/common/WorkspacePageTitle'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

/** One scroll owner, title rhythm and footer for settings panes. */
export function SettingsPage({
  title,
  children,
  footer,
  wide = false,
  headerActions,
  className,
}: {
  title: ReactNode
  children: ReactNode
  footer?: ReactNode
  wide?: boolean
  headerActions?: ReactNode
  className?: string
}) {
  const scrollRef = useNavigationScroll<HTMLElement>()
  return (
    <div
      className={cn(
        'vestry-settings-page flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background',
        className
      )}
    >
      <main ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-12 lg:px-16">
        <div className={cn('mx-auto flex w-full flex-col gap-6', !wide && 'max-w-4xl')}>
          <header
            className={cn('mb-2', headerActions && 'flex items-center justify-between gap-4')}
          >
            <WorkspacePageTitle>{title}</WorkspacePageTitle>
            {headerActions}
          </header>
          {children}
        </div>
      </main>
      {footer && (
        <footer className="shrink-0 border-t border-border-soft px-8 py-3 lg:px-16">
          <div className="mx-auto flex w-full max-w-4xl justify-end gap-2">{footer}</div>
        </footer>
      )}
    </div>
  )
}

export function SettingsRow({
  id,
  children,
  className,
}: {
  id?: string
  children: ReactNode
  className?: string
}) {
  return (
    <div
      id={id}
      tabIndex={-1}
      className={cn(
        'settings-target grid min-h-16 gap-4 p-4 outline-none sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8',
        className
      )}
    >
      {children}
    </div>
  )
}
