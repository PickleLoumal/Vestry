import { cn } from '@/lib/utils'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import {
  type ComponentProps,
  type CSSProperties,
  type ReactNode,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { PopoverContent } from './popover'

const CASCADE_VIEWPORT_MARGIN = 3

function readPreferredTop(style: CSSProperties | undefined): number {
  const raw = style?.top
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw
  if (typeof raw === 'string') {
    const parsed = Number.parseFloat(raw)
    if (Number.isFinite(parsed)) return parsed
  }
  return 0
}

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
        // Reset PopoverContent's default `p-4` before applying menu padding.
        'w-[174px] rounded-[14px] border-zinc-200/90 bg-white p-0 px-3 pt-2 pb-2 text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.05),0_14px_36px_rgba(0,0,0,0.12)]',
        className
      )}
      {...props}
    />
  )
}

export function VestrySelectionMenuLabel({ children }: { children: ReactNode }) {
  return (
    <p className="mb-1 text-[13px] font-normal leading-4 tracking-[-0.01em] text-zinc-400">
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
      className="-mx-2 flex h-7 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[-0.01em] text-zinc-900 transition-colors hover:bg-zinc-100/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
      onClick={onSelect}
    >
      <span className="min-w-0 flex-1 truncate">{label}</span>
      <span className="flex w-3.5 shrink-0 items-center justify-end text-zinc-900" aria-hidden>
        {selected ? <VestrySelectionMenuCheckmark /> : null}
      </span>
    </button>
  )
}

export function VestrySelectionMenuSeparator() {
  return <div className="mt-2 mb-2.5 h-px bg-zinc-200/80" />
}

/** Root-menu cascade row: Label · value › (keeps root visible; submenu flies out) */
export function VestrySelectionMenuNavRow({
  label,
  value,
  active = false,
  onSelect,
  onHover,
}: {
  label: string
  value: string
  active?: boolean
  onSelect: () => void
  onHover?: () => void
}) {
  return (
    <button
      type="button"
      aria-expanded={active}
      className={cn(
        '-mx-2 flex h-8 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[-0.01em] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
        active ? 'bg-zinc-100/90' : 'hover:bg-zinc-100/90'
      )}
      onClick={onSelect}
      onMouseEnter={onHover}
    >
      <span className="shrink-0 text-zinc-900">{label}</span>
      <span className="min-w-0 flex-1 truncate text-right text-zinc-400">{value}</span>
      <ChevronRight className="size-3.5 shrink-0 text-zinc-400" strokeWidth={1.75} aria-hidden />
    </button>
  )
}

/** Floating cascade panel shell (sibling flyout next to the root menu). */
export function VestrySelectionMenuCascade({
  className,
  children,
  side = 'right',
  style,
  viewportMargin = CASCADE_VIEWPORT_MARGIN,
}: {
  className?: string
  children: ReactNode
  /** Prefer right (Cursor-style). Flips to left when the right edge would overflow. */
  side?: 'left' | 'right'
  style?: CSSProperties
  /** Minimum gap from viewport edges (px). */
  viewportMargin?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  const preferredTop = readPreferredTop(style)
  const [resolvedSide, setResolvedSide] = useState<'left' | 'right'>(side)

  // top / maxHeight are applied imperatively inside reposition() — never via
  // the React style prop. Relying on a re-render to restore the clamped value
  // breaks when state bails out (e.g. re-selecting an option only toggles a
  // checkmark), leaving the measurement value in the DOM.
  useLayoutEffect(() => {
    const el = ref.current
    const parent = el?.offsetParent
    if (!el || !(parent instanceof HTMLElement)) return

    const reposition = () => {
      const margin = Math.max(0, viewportMargin)
      const vh = window.innerHeight
      const vw = window.innerWidth
      const maxHeight = Math.max(0, vh - margin * 2)
      const parentRect = parent.getBoundingClientRect()
      const gap = 16 // ml-4 / mr-4

      // Constrain height first so vertical collision uses the clamped box.
      el.style.maxHeight = `${maxHeight}px`
      el.style.top = `${preferredTop}px`
      const panelRect = el.getBoundingClientRect()
      const height = panelRect.height
      const width = panelRect.width

      let nextSide = side
      if (side === 'right') {
        if (parentRect.right + gap + width > vw - margin) {
          if (parentRect.left - gap - width >= margin) nextSide = 'left'
        }
      } else if (parentRect.left - gap - width < margin) {
        if (parentRect.right + gap + width <= vw - margin) nextSide = 'right'
      }

      let viewportTop = parentRect.top + preferredTop
      if (viewportTop + height > vh - margin) {
        viewportTop = vh - margin - height
      }
      if (viewportTop < margin) {
        viewportTop = margin
      }
      el.style.top = `${viewportTop - parentRect.top}px`

      setResolvedSide(nextSide)
    }

    reposition()
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
  }, [children, preferredTop, side, viewportMargin])

  const { top: _styleTop, maxHeight: _styleMaxHeight, ...restStyle } = style ?? {}
  void _styleTop
  void _styleMaxHeight

  return (
    <div
      ref={ref}
      style={restStyle}
      className={cn(
        'absolute z-50 w-[210px] overflow-y-auto overscroll-contain rounded-[14px] border border-zinc-200/90 bg-white px-3 py-2.5 text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.05),0_14px_36px_rgba(0,0,0,0.12)]',
        resolvedSide === 'left' ? 'right-full mr-4' : 'left-full ml-4',
        className
      )}
    >
      {children}
    </div>
  )
}

/** Submenu title with back control to return to the root menu. */
export function VestrySelectionMenuBackLabel({
  children,
  onBack,
}: {
  children: ReactNode
  onBack: () => void
}) {
  return (
    <button
      type="button"
      onClick={onBack}
      className="-mx-2 mb-1 flex h-7 w-[calc(100%+1rem)] items-center gap-1 rounded-[10px] px-2 text-left text-[13px] font-normal leading-4 tracking-[-0.01em] text-zinc-400 transition-colors hover:bg-zinc-100/90 hover:text-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
    >
      <ChevronLeft className="size-3.5 shrink-0" strokeWidth={1.75} aria-hidden />
      <span>{children}</span>
    </button>
  )
}
