import { cn } from '@/lib/utils'
import { isLocalAppMode } from '@/shared/api/runtime'

export function UserAuthLoadingShell() {
  const desktopShell = isLocalAppMode()

  return (
    // biome-ignore lint/a11y/useSemanticElements: this status owns a full layout shell; output only permits phrasing content.
    <div
      role="status"
      aria-label="Restoring your Vestry workspace"
      data-testid="user-auth-loading"
      className="relative flex h-screen w-full overflow-hidden bg-shell-muted font-sans"
    >
      <aside
        aria-hidden
        data-testid="user-auth-loading-sidebar"
        className="hidden w-[248px] shrink-0 flex-col bg-shell-muted px-3 pb-3 md:flex"
      >
        <div className={desktopShell ? 'electron-titlebar-h shrink-0' : 'h-14 shrink-0'} />
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col pr-2 pb-2 pl-2 md:pl-0">
        <div
          aria-hidden
          className={cn('h-8 shrink-0', {
            'mt-[5px] mb-1': desktopShell,
            'mt-2.5 mb-3.5': !desktopShell,
          })}
        />

        <main
          data-testid="user-auth-loading-content"
          className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[10px] bg-background shadow-[0_1px_2px_rgba(0,0,0,calc(0.03*var(--shadow-strength))),0_8px_24px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))]"
        >
          <div aria-hidden className="flex h-11 shrink-0 items-center px-4" />
        </main>
      </div>
    </div>
  )
}
