import { InformationCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export function RowInfoHover({ note }: { note: React.ReactNode }) {
  return (
    <button
      type="button"
      className="group/info relative inline-flex size-4 shrink-0 cursor-help items-center justify-center rounded-full text-disabled transition-colors hover:text-secondary-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-foreground/10"
    >
      <HugeiconsIcon icon={InformationCircleIcon} size={12} strokeWidth={1.7} aria-hidden />
      <span
        role="tooltip"
        className="pointer-events-none absolute left-1/2 top-full z-30 mt-1.5 w-max max-w-[220px] -translate-x-1/2 rounded-md border border-border/80 bg-background px-2.5 py-1.5 text-[11px] font-normal leading-snug text-muted-foreground opacity-0 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)] transition-opacity duration-150 group-hover/info:opacity-100 group-focus/info:opacity-100"
      >
        {note}
      </span>
    </button>
  )
}
