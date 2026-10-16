import { useNavigationScroll } from '@/components/layout/NavigationState'
import { WorkspacePageTitle } from '@/components/common/WorkspacePageTitle'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

/** One scroll owner, title rhythm and footer for settings panes. */
export function SettingsPage({
  title,
  children,
  footer,
}: {
  title: ReactNode
  children: ReactNode
  footer?: ReactNode
}) {
  const scrollRef = useNavigationScroll<HTMLElement>()
  return (
    <div className="vestry-settings-page flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background">
      <main ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-12 lg:px-16">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <WorkspacePageTitle>{title}</WorkspacePageTitle>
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
