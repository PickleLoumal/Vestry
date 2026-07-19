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

/** Shared surface for Popover content and caret-anchored shells (e.g. @-mentions). */
export const vestrySelectionMenuShellClassName =
  'rounded-[14px] border border-zinc-200/90 bg-white px-3 pt-2 pb-1 text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.05),0_14px_36px_rgba(0,0,0,0.12)]'

const CASCADE_VIEWPORT_MARGIN = 3
/** Must match `w-[210px]` on the cascade shell. */
const CASCADE_PANEL_WIDTH_PX = 210
/** First flyout offset from the root — `ml-4` (16px); the root's own px-3
 * padding eats ~12px of it, so the *visible* L1→L2 gap is only ~4px. */
const CASCADE_COLUMN_GAP_PX = 16
/** Visible gap between stacked flyout columns (L2→L3…). Kept tight to match
 * the ~4px visible L1→L2 gap; deeper columns are measured edge-to-edge from
 * the root origin, so there is no padding to subtract here. */
const CASCADE_STACK_GAP_PX = 4

function readPreferredTop(style: CSSProperties | undefined): number {
  const raw = style?.top
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw
  if (typeof raw === 'string') {
    const parsed = Number.parseFloat(raw)
    if (Number.isFinite(parsed)) return parsed
  }
  return 0
}

/** Horizontal inset from the root’s near edge to this panel’s near edge. */
function cascadeStackInsetPx(stackIndex: number): number {
  const index = Math.max(0, Math.floor(stackIndex))
  if (index <= 0) return CASCADE_COLUMN_GAP_PX
  return CASCADE_COLUMN_GAP_PX + index * (CASCADE_PANEL_WIDTH_PX + CASCADE_STACK_GAP_PX)
}

type VestrySelectionMenuContentProps = ComponentProps<typeof PopoverContent>

/** Non-Popover shell for menus positioned outside Radix (caret-anchored mentions). */
export function VestrySelectionMenuShell({
  className,
  ...props
}: ComponentProps<'div'>) {
  return <div className={cn(vestrySelectionMenuShellClassName, className)} {...props} />
}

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
        // Labeled menus need pt-2 above the section label; keep pb-1 so the last
        // option does not sit on an empty cushion (pt-2/pb-2 looked bottom-heavy).
        // Label-less roots (ChatModelEffortPicker) override to pt-1 pb-1.
        'w-[174px] border-zinc-200/90 p-0',
        vestrySelectionMenuShellClassName,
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
  active = false,
  icon,
  value,
  showCheck = true,
  onSelect,
  onMouseEnter,
  className,
  ...buttonProps
}: {
  label: ReactNode
  selected: boolean
  /** Keyboard / hover highlight without implying a committed checkmark. */
  active?: boolean
  /** Leading mark (e.g. account network / wallet). Omit for text-only rows. */
  icon?: ReactNode
  /** Optional trailing meta (e.g. masked card last4). */
  value?: ReactNode
  /** Mentions omit the checkmark column. */
  showCheck?: boolean
  onSelect: () => void
  onMouseEnter?: () => void
  className?: string
} & Omit<ComponentProps<'button'>, 'type' | 'onClick' | 'children' | 'onMouseEnter'>) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      className={cn(
        '-mx-2 flex h-7 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[-0.01em] text-zinc-900 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
        icon != null && 'h-8',
        active ? 'bg-zinc-100/90' : 'hover:bg-zinc-100/90',
        className
      )}
      onClick={onSelect}
      onMouseEnter={onMouseEnter}
      {...buttonProps}
    >
      {icon != null ? (
        <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
          {icon}
        </span>
      ) : null}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {value != null && value !== '' ? (
        <span className="min-w-0 shrink-0 truncate text-right text-[11px] tracking-[-0.01em] text-zinc-400 tabular-nums">
          {value}
        </span>
      ) : null}
      {showCheck ? (
        <span className="flex w-3.5 shrink-0 items-center justify-end text-zinc-900" aria-hidden>
          {selected ? <VestrySelectionMenuCheckmark /> : null}
        </span>
      ) : null}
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
  className,
  ...buttonProps
}: {
  label: string
  value: string
  active?: boolean
  onSelect: () => void
  onHover?: () => void
  className?: string
} & Omit<ComponentProps<'button'>, 'type' | 'onClick' | 'children' | 'onMouseEnter'>) {
  return (
    <button
      type="button"
      aria-expanded={active}
      className={cn(
        '-mx-2 flex h-8 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[-0.01em] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
        active ? 'bg-zinc-100/90' : 'hover:bg-zinc-100/90',
        className
      )}
      onClick={onSelect}
      onMouseEnter={onHover}
      {...buttonProps}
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
  /** 0 = first flyout (L2). 1 = next column (L3), same gap as L1→L2. */
  stackIndex = 0,
  /**
   * Columns that must fit on the preferred side (including this panel).
   * Keep L2/L3 in sync when a deeper column is open so they flip together.
   */
  reserveColumns,
  'aria-label': ariaLabel,
  ...divProps
}: {
  className?: string
  children: ReactNode
  /** Prefer right (Cursor-style). Flips to left when the right edge would overflow. */
  side?: 'left' | 'right'
  style?: CSSProperties
  /** Minimum gap from viewport edges (px). */
  viewportMargin?: number
  stackIndex?: number
  reserveColumns?: number
  'aria-label'?: string
} & Omit<ComponentProps<'div'>, 'className' | 'children' | 'style'>) {
  const ref = useRef<HTMLDivElement>(null)
  const preferredTop = readPreferredTop(style)
  const resolvedStackIndex = Math.max(0, Math.floor(stackIndex))
  const stackInsetPx = cascadeStackInsetPx(resolvedStackIndex)
  const flipColumns = Math.max(
    resolvedStackIndex + 1,
    Math.max(1, Math.floor(reserveColumns ?? resolvedStackIndex + 1))
  )
  const flipReachPx = cascadeStackInsetPx(flipColumns - 1) + CASCADE_PANEL_WIDTH_PX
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

      // Constrain height first so vertical collision uses the clamped box.
      el.style.maxHeight = `${maxHeight}px`
      el.style.top = `${preferredTop}px`
      const panelRect = el.getBoundingClientRect()
      const height = panelRect.height

      let nextSide = side
      if (side === 'right') {
        if (parentRect.right + flipReachPx > vw - margin) {
          if (parentRect.left - flipReachPx >= margin) nextSide = 'left'
        }
      } else if (parentRect.left - flipReachPx < margin) {
        if (parentRect.right + flipReachPx <= vw - margin) nextSide = 'right'
      }

      let viewportTop = parentRect.top + preferredTop
      if (viewportTop + height > vh - margin) {
        viewportTop = vh - margin - height
      }
      if (viewportTop < margin) {
        viewportTop = margin
      }
      el.style.top = `${viewportTop - parentRect.top}px`

      setResolvedSide((prev) => (prev === nextSide ? prev : nextSide))
    }

    reposition()
    const resizeObserver = new ResizeObserver(reposition)
    resizeObserver.observe(el)
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      resizeObserver.disconnect()
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
    // Prefer ResizeObserver over `children` so parent re-renders (new element
    // identities) do not rebind listeners or force side-state updates.
  }, [flipReachPx, preferredTop, side, viewportMargin])

  const { top: _styleTop, maxHeight: _styleMaxHeight, ...restStyle } = style ?? {}
  void _styleTop
  void _styleMaxHeight

  // stackIndex > 0 uses inline left/right so JIT does not need dynamic class names.
  const stackedStyle: CSSProperties | undefined =
    resolvedStackIndex > 0
      ? resolvedSide === 'left'
        ? { right: `calc(100% + ${stackInsetPx}px)`, marginRight: 0, left: 'auto' }
        : { left: `calc(100% + ${stackInsetPx}px)`, marginLeft: 0, right: 'auto' }
      : undefined

  return (
    <div
      ref={ref}
      style={{ ...restStyle, ...stackedStyle }}
      aria-label={ariaLabel}
      className={cn(
        // Labeled flyouts: keep top air for the section label; use pb-1 so the
        // last option does not sit on an empty cushion (same as Content shell).
        'absolute z-50 w-[210px] overflow-y-auto overscroll-contain rounded-[14px] border border-zinc-200/90 bg-white px-3 pt-2.5 pb-1 text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.05),0_14px_36px_rgba(0,0,0,0.12)]',
        resolvedStackIndex === 0 &&
          (resolvedSide === 'left' ? 'right-full mr-4' : 'left-full ml-4'),
        resolvedStackIndex > 0 && 'z-[60]',
        className
      )}
      {...divProps}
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
