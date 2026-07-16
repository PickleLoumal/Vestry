import { cn } from '@/lib/utils'
import type { ComponentProps, ReactNode } from 'react'
import { PopoverContent } from './popover'

type VestrySelectionMenuContentProps = ComponentProps<typeof PopoverContent>

export function VestrySelectionMenuContent({
  className,
  align = 'end',
  side = 'bottom',
  sideOffset = 6,
  ...props
}: VestrySelectionMenuContentProps) {
  return (
    <PopoverContent
      align={align}
      side={side}
      sideOffset={sideOffset}
      className={cn(
        'w-[174px] rounded-[14px] border-zinc-200/90 bg-white px-3 py-2.5 text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.05),0_14px_36px_rgba(0,0,0,0.12)]',
        className
      )}
      {...props}
    />
  )
}

export function VestrySelectionMenuLabel({ children }: { children: ReactNode }) {
  return (
    <p className="mb-1 text-[13px] font-medium leading-4 tracking-[-0.01em] text-zinc-400">
      {children}
    </p>
  )
}

function VestrySelectionMenuCheckmark() {
  return (
    <svg width="14" height="14" viewBox="0 0 18 18" fill="none" aria-hidden className="shrink-0">
      <title>Selected</title>
      <path
        d="M2 8.5L6.25 13.25L15.5 3.25"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function VestrySelectionMenuOption({
  label,
  selected,
  onSelect,
}: {
  label: ReactNode
  selected: boolean
  onSelect: () => void
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      className="-mx-2 flex h-7 w-[calc(100%+1rem)] items-center rounded-[8px] px-2 text-left text-[13px] font-medium tracking-[-0.01em] text-zinc-900 transition-colors hover:bg-zinc-100/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
      onClick={onSelect}
    >
      <span className="flex w-5 shrink-0 items-center justify-start" aria-hidden>
        {selected ? <VestrySelectionMenuCheckmark /> : null}
      </span>
      <span className="min-w-0 flex-1 truncate">{label}</span>
    </button>
  )
}

export function VestrySelectionMenuSeparator() {
  return <div className="mt-2 mb-2.5 h-px bg-zinc-200/80" />
}
