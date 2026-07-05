import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export function MatchBadge({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] font-medium leading-none text-emerald-700">
      <span className="inline-flex size-3 items-center justify-center rounded-full bg-emerald-600 text-white">
        <HugeiconsIcon icon={Tick02Icon} size={8} strokeWidth={3} aria-hidden />
      </span>
      <span>{children}</span>
    </span>
  )
}
