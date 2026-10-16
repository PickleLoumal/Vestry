import type { ReactNode } from 'react'

export const MENU_TIMELINE_ROW_CLASS = 'h-[26px] gap-1.5'

/** Shared marker alignment and connector for compact menu timelines. */
export function MenuTimeline({ children }: { children: ReactNode }) {
  return (
    <div className="relative">
      <div
        aria-hidden
        className="pointer-events-none absolute bottom-3 left-2 top-3 w-px -translate-x-1/2 bg-border-soft dark:bg-border-strong"
      />
      {children}
    </div>
  )
}
