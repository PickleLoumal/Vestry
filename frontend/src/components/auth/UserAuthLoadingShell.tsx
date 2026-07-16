import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { isLocalAppMode } from '@/shared/api/runtime'

const SIDEBAR_ROWS = [
  { id: 'overview', width: 'w-24' },
  { id: 'transactions', width: 'w-20' },
  { id: 'accounts', width: 'w-28' },
  { id: 'goals', width: 'w-16' },
] as const

const CHAT_ROWS = [
  { id: 'chat-one', width: 'w-[72%]' },
  { id: 'chat-two', width: 'w-[58%]' },
  { id: 'chat-three', width: 'w-[66%]' },
] as const

function LoadingBlock({ className }: { className: string }) {
  return (
    <Skeleton aria-hidden className={cn('bg-zinc-200/65 motion-reduce:animate-none', className)} />
  )
}

export function UserAuthLoadingShell() {
  const desktopShell = isLocalAppMode()

  return (
    // biome-ignore lint/a11y/useSemanticElements: this status owns a full layout shell; output only permits phrasing content.
    <div
      role="status"
      aria-label="Restoring your Vestry workspace"
      data-testid="user-auth-loading"
      className="relative flex h-screen w-full overflow-hidden bg-[#F3F3F4] font-sans"
    >
      <aside
        aria-hidden
        data-testid="user-auth-loading-sidebar"
        className="hidden w-[248px] shrink-0 flex-col bg-[#F3F3F4] px-3 pb-3 md:flex"
      >
        <div className={desktopShell ? 'electron-titlebar-h shrink-0' : 'h-14 shrink-0'} />

        <div className="space-y-1.5">
          {SIDEBAR_ROWS.map((row) => (
            <div key={row.id} className="flex h-8 items-center gap-3 px-2">
              <LoadingBlock className="size-4 shrink-0 rounded-[5px]" />
              <LoadingBlock className={cn('h-2.5 rounded-full', row.width)} />
            </div>
          ))}
        </div>

        <div className="mt-5 px-2">
          <LoadingBlock className="h-2 w-10 rounded-full" />
        </div>
        <div className="mt-2 space-y-1">
          {CHAT_ROWS.map((row) => (
            <div key={row.id} className="flex h-8 items-center px-2">
              <LoadingBlock className={cn('h-2.5 rounded-full bg-zinc-200/55', row.width)} />
            </div>
          ))}
        </div>

        <div className="mt-auto flex items-center gap-2.5 border-t border-zinc-200/70 px-1 pt-3">
          <LoadingBlock className="size-7 shrink-0 rounded-full" />
          <div className="space-y-1.5">
            <LoadingBlock className="h-2.5 w-24 rounded-full" />
            <LoadingBlock className="h-2 w-16 rounded-full bg-zinc-200/50" />
          </div>
        </div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col pr-2 pb-2 pl-2 md:pl-0">
        <div
          aria-hidden
          className={cn('flex h-8 shrink-0 items-center gap-2', {
            'mt-[5px] mb-1': desktopShell,
            'mt-2.5 mb-3.5': !desktopShell,
          })}
        >
          <LoadingBlock className="h-7 w-28 rounded-[8px]" />
          <LoadingBlock className="hidden h-7 w-36 rounded-[8px] sm:block" />
          <div className="flex-1" />
          <LoadingBlock className="hidden h-7 w-44 rounded-[8px] md:block" />
        </div>

        <main
          data-testid="user-auth-loading-content"
          className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[10px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_8px_24px_rgba(0,0,0,0.04)]"
        >
          <div
            aria-hidden
            className="flex h-11 shrink-0 items-center border-b border-zinc-100 px-4"
          >
            <LoadingBlock className="h-2.5 w-20 rounded-full bg-zinc-200/55" />
          </div>

          <div aria-hidden className="mx-auto w-full max-w-[82rem] space-y-5 p-5 md:p-8">
            <div className="space-y-2">
              <LoadingBlock className="h-5 w-36 rounded-[6px]" />
              <LoadingBlock className="h-2.5 w-56 rounded-full bg-zinc-200/50" />
            </div>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {['one', 'two', 'three', 'four'].map((key) => (
                <LoadingBlock key={key} className="h-24 rounded-[12px] bg-zinc-100" />
              ))}
            </div>
            <LoadingBlock className="h-44 w-full rounded-[12px] bg-zinc-100" />
          </div>
        </main>
      </div>
    </div>
  )
}
