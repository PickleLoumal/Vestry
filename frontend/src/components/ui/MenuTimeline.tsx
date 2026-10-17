import type { ReactNode } from 'react'

export const MENU_TIMELINE_ROW_CLASS = 'h-[26px] gap-1.5'

/** Shared marker alignment and connector for compact menu timelines. */
export function MenuTimeline({ children }: { children: ReactNode }) {
  return (
    <div className="relative">
      <div
        aria-hidden
        className="pointer-events-none absolute bottom-[13px] left-2 top-[13px] w-px -translate-x-1/2 bg-border-soft dark:bg-border-strong"
        style={{
          // Each 26px row has a 6px marker, with a 3px gap on either side.
          maskImage:
            'repeating-linear-gradient(to bottom, transparent 0 6px, #000 6px 20px, transparent 20px 26px)',
        }}
      />
      {children}
    </div>
  )
}
