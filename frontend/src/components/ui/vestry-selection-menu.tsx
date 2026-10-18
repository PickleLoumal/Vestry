import { ContextMenu } from '@base-ui/react/context-menu'
import { cn } from '@/lib/utils'
import { HugeiconsIcon } from '@hugeicons/react'
import * as SelectPrimitive from '@radix-ui/react-select'
import { ChevronLeft, ChevronRight } from '@/components/icons/AppIcons'
import {
  type CSSProperties,
  type ComponentProps,
  type MouseEventHandler,
  type ReactNode,
  forwardRef,
  memo,
  useCallback,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { ArrowDown01Icon, ArrowUp01Icon } from '../common/sharpArrowIcons'
import { Popover, PopoverContent, PopoverTrigger } from './popover'

/** Shared surface for Popover content and caret-anchored shells (e.g. @-mentions). */
// Expand the corner region for a continuous curve; retain 14px on older engines.
export const vestrySelectionMenuRadiusClassName =
  'rounded-[14px] sm:rounded-[14px] supports-[corner-shape:squircle]:rounded-[25.2px] sm:supports-[corner-shape:squircle]:rounded-[25.2px] supports-[corner-shape:squircle]:[corner-shape:squircle]'

export const vestrySelectionMenuOptionClassName =
  '-mx-2 flex h-7 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] text-foreground transition-colors focus-visible:bg-accent/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong'

export const vestrySelectionMenuShellClassName = `${vestrySelectionMenuRadiusClassName} border border-border/90 bg-popover px-3 pt-2 pb-1 text-popover-foreground shadow-[0_1px_2px_rgba(0,0,0,calc(0.05*var(--shadow-strength))),0_14px_36px_rgba(0,0,0,calc(0.12*var(--shadow-strength)))] dark:shadow-[0_8px_16px_-4px_#0000001f]`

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

type VestrySelectionMenuContentProps = Omit<ComponentProps<typeof PopoverContent>, 'children'> & {
  children?: ReactNode | (() => ReactNode)
}

// Evaluate large option lists inside Radix's mounted content. Radix continues to
// own presence, focus and exit animations; closed cell menus do no list work.
function SelectionMenuBody({ render }: { render: () => ReactNode }) {
  return render()
}

/** Non-Popover shell for menus positioned outside Radix (caret-anchored mentions). */
export function VestrySelectionMenuShell({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn(vestrySelectionMenuShellClassName, className)} {...props} />
}

export function VestrySelectionMenuContent({
  className,
  children,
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
        'w-[174px] border-border/90 p-0',
        vestrySelectionMenuShellClassName,
        className
      )}
      {...props}
    >
      {typeof children === 'function' ? <SelectionMenuBody render={children} /> : children}
    </PopoverContent>
  )
}

export function VestrySelectionMenuLabel({ children }: { children: ReactNode }) {
  return (
    <p className="mb-1 font-normal text-[13px] leading-4 tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] text-subtle">
      {children}
    </p>
  )
}

/** Search header used by Vestry selection menus with long option sets. */
export function VestrySelectionMenuSearchInput({ className, ...props }: ComponentProps<'input'>) {
  return (
    <>
      <input
        className={cn(
          'h-8 w-full shrink-0 border-0 bg-transparent px-0.5 text-[13px] tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] text-foreground outline-none placeholder:text-subtle focus-visible:outline-none',
          className
        )}
        {...props}
      />
      <div className="mb-1 h-px shrink-0 bg-surface-pressed/80" aria-hidden />
    </>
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
  onSelect: MouseEventHandler<HTMLButtonElement>
  onMouseEnter?: ComponentProps<'button'>['onMouseEnter']
  className?: string
} & Omit<
  ComponentProps<'button'>,
  'type' | 'value' | 'onClick' | 'onSelect' | 'children' | 'onMouseEnter'
>) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      className={cn(
        vestrySelectionMenuOptionClassName,
        icon != null && 'h-8',
        active ? 'bg-accent/90' : 'hover:bg-accent/90',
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
        <span className="min-w-0 shrink-0 truncate text-right text-[11px] tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] text-subtle tabular-nums">
          {value}
        </span>
      ) : null}
      {showCheck ? (
        <span className="flex w-3.5 shrink-0 items-center justify-end text-foreground" aria-hidden>
          {selected ? <VestrySelectionMenuCheckmark /> : null}
        </span>
      ) : null}
    </button>
  )
}

export interface VestrySelectionOption {
  value: string
  label: string
  icon?: ReactNode
  disabled?: boolean
}

/** Stable item identity avoids repainting unchanged options while filtering. */
const SelectionOptionRow = memo(function SelectionOptionRow({ option, selected, onSelectValue, className }: {
  option: VestrySelectionOption
  selected: boolean
  onSelectValue: (value: string) => void
  className?: string
}) {
  const select = useCallback(() => onSelectValue(option.value), [onSelectValue, option.value])
  return <VestrySelectionMenuOption className={className} label={option.label} icon={option.icon}
    selected={selected} disabled={option.disabled} onSelect={select} />
})

type VestrySelectionTriggerProps = Omit<
  ComponentProps<'button'>,
  'children' | 'id' | 'disabled' | 'aria-label'
> & {
  id?: string
  contentId: string
  open: boolean
  disabled?: boolean
  ariaLabel?: string
  label?: string
  icon?: ReactNode
  placeholder: string
  triggerClassName?: string
}

const VestrySelectionTrigger = forwardRef<HTMLButtonElement, VestrySelectionTriggerProps>(
  (
    {
      id,
      contentId,
      open,
      disabled,
      ariaLabel,
      label,
      icon,
      placeholder,
      triggerClassName,
      ...buttonProps
    },
    ref
  ) => (
    <button
      ref={ref}
      type="button"
      {...buttonProps}
      // biome-ignore lint/a11y/useSemanticElements: popover selection follows the ARIA combobox button pattern.
      role="combobox"
      aria-expanded={open}
      aria-controls={contentId}
      aria-label={ariaLabel}
      disabled={disabled}
      id={id}
      className={cn(
        'flex h-10 w-full items-center justify-between gap-2 rounded-[10px] border border-border bg-background px-3 text-left text-[13px] font-normal text-foreground transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:pointer-events-none disabled:opacity-50',
        triggerClassName
      )}
    >
      <span className="flex min-w-0 items-center gap-2">
        {icon != null ? (
          <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
            {icon}
          </span>
        ) : null}
        <span className={cn('min-w-0 truncate whitespace-nowrap', !label && 'text-subtle')}>
          {label ?? placeholder}
        </span>
      </span>
      <HugeiconsIcon
        icon={ArrowDown01Icon}
        size={13}
        strokeWidth={1.7}
        className="shrink-0 text-subtle"
        aria-hidden
      />
    </button>
  )
)

VestrySelectionTrigger.displayName = 'VestrySelectionTrigger'

/** Flat selector for short option sets using Vestry's canonical trigger and menu. */
export function VestrySelection({
  options,
  value,
  onValueChange,
  placeholder = 'Select…',
  disabled,
  triggerClassName,
  contentClassName,
  viewportClassName,
  id,
  ariaLabel,
}: {
  options: VestrySelectionOption[]
  value?: string
  onValueChange: (value: string) => void
  placeholder?: string
  disabled?: boolean
  triggerClassName?: string
  contentClassName?: string
  viewportClassName?: string
  id?: string
  ariaLabel?: string
}) {
  const generatedId = useId()
  const contentId = `${id ?? generatedId}-menu`
  const [open, setOpen] = useState(false)
  const viewportRef = useRef<HTMLDivElement>(null)
  const selectedOption = useMemo(
    () => options.find((option) => option.value === value),
    [options, value]
  )

  const selectValue = useCallback((next: string) => {
    onValueChange(next)
    setOpen(false)
  }, [onValueChange])

  useLayoutEffect(() => {
    if (!open) return
    const viewport = viewportRef.current
    const selected = viewport?.querySelector<HTMLElement>('[aria-pressed="true"]')
    if (!viewport || !selected) return

    const viewportRect = viewport.getBoundingClientRect()
    const selectedRect = selected.getBoundingClientRect()
    const targetTop =
      viewport.scrollTop +
      (selectedRect.top - viewportRect.top) -
      (viewport.clientHeight - selectedRect.height) / 2
    viewport.scrollTo({ top: Math.max(0, targetTop), behavior: 'auto' })
  }, [open, value])

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <VestrySelectionTrigger
          id={id}
          contentId={contentId}
          open={open}
          disabled={disabled}
          ariaLabel={ariaLabel}
          label={selectedOption?.label}
          icon={selectedOption?.icon}
          placeholder={placeholder}
          triggerClassName={triggerClassName}
        />
      </PopoverTrigger>
      <VestrySelectionMenuContent
        id={contentId}
        align="start"
        side="bottom"
        sideOffset={6}
        className={cn(
          'w-[var(--radix-popover-trigger-width)] min-w-[12rem] pt-1 pb-1',
          contentClassName
        )}
      >
        {() => <div
          ref={viewportRef}
          data-vestry-selection-viewport
          className={cn('-mx-2 px-2', viewportClassName)}
          onWheelCapture={(event) => event.stopPropagation()}
          onTouchMoveCapture={(event) => event.stopPropagation()}
        >
          {options.map((option) => (
            <SelectionOptionRow key={option.value} option={option}
              selected={option.value === value} onSelectValue={selectValue} />
          ))}
        </div>}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

/**
 * Compact selector whose committed item stays aligned with its trigger while
 * the option list expands above and below it.
 */
export function VestryItemAlignedSelection({
  options,
  value,
  onValueChange,
  placeholder = 'Select…',
  disabled,
  triggerClassName,
  contentClassName,
  itemClassName,
  id,
  ariaLabel,
}: {
  options: VestrySelectionOption[]
  value?: string
  onValueChange: (value: string) => void
  placeholder?: string
  disabled?: boolean
  triggerClassName?: string
  contentClassName?: string
  itemClassName?: string
  id?: string
  ariaLabel?: string
}) {
  const selectedOption = options.find((option) => option.value === value)

  return (
    <SelectPrimitive.Root value={value} onValueChange={onValueChange} disabled={disabled}>
      <SelectPrimitive.Trigger
        id={id}
        aria-label={ariaLabel}
        className={cn(
          'flex h-10 w-full items-center justify-between gap-2 rounded-[10px] border border-border bg-background px-3 text-left text-[13px] font-normal text-foreground transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:pointer-events-none disabled:opacity-50',
          triggerClassName
        )}
      >
        <span className="flex min-w-0 items-center gap-2">
          {selectedOption?.icon}
          <SelectPrimitive.Value
            placeholder={placeholder}
            className="min-w-0 truncate whitespace-nowrap"
          />
        </span>
        <SelectPrimitive.Icon asChild>
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={13}
            strokeWidth={1.7}
            className="shrink-0 text-subtle"
            aria-hidden
          />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="item-aligned"
          className={cn(
            'relative z-50 max-h-[calc(100vh-1rem)] min-w-[var(--radix-select-trigger-width)] overflow-hidden p-0',
            vestrySelectionMenuShellClassName,
            'p-1',
            contentClassName
          )}
        >
          <SelectPrimitive.ScrollUpButton className="flex h-6 cursor-default items-center justify-center text-muted-foreground">
            <HugeiconsIcon icon={ArrowUp01Icon} size={12} strokeWidth={1.6} aria-hidden />
          </SelectPrimitive.ScrollUpButton>
          <SelectPrimitive.Viewport className="p-0">
            {options.map((option) => (
              <SelectPrimitive.Item
                key={option.value}
                value={option.value}
                disabled={option.disabled}
                className={cn(
                  'relative flex h-7 w-full cursor-default select-none items-center whitespace-nowrap rounded-[10px] px-1 pr-6 text-[13px] font-normal tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] text-foreground outline-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-muted/90 data-[state=checked]:bg-muted/90',
                  itemClassName
                )}
              >
                <span className="flex min-w-0 items-center gap-2">
                  {option.icon}
                  <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
                </span>
                <span className="absolute right-2 flex size-3.5 items-center justify-center">
                  <SelectPrimitive.ItemIndicator>
                    <VestrySelectionMenuCheckmark />
                  </SelectPrimitive.ItemIndicator>
                </span>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
          <SelectPrimitive.ScrollDownButton className="flex h-6 cursor-default items-center justify-center text-muted-foreground">
            <HugeiconsIcon icon={ArrowDown01Icon} size={12} strokeWidth={1.6} aria-hidden />
          </SelectPrimitive.ScrollDownButton>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  )
}

export interface VestrySearchableSelectionOption extends VestrySelectionOption {
  keywords?: string[]
}

/** Flat searchable selector using Vestry's selection surface, rows, and search header. */
export function VestrySearchableSelection({
  options,
  value,
  onValueChange,
  placeholder = 'Select…',
  searchPlaceholder = 'Search…',
  emptyText = 'No results found.',
  disabled,
  triggerClassName,
  contentClassName,
  id,
  ariaLabel,
}: {
  options: VestrySearchableSelectionOption[]
  value?: string
  onValueChange: (value: string) => void
  placeholder?: string
  searchPlaceholder?: string
  emptyText?: string
  disabled?: boolean
  triggerClassName?: string
  contentClassName?: string
  id?: string
  ariaLabel?: string
}) {
  const generatedId = useId()
  const contentId = `${id ?? generatedId}-menu`
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const normalizedSearch = search.trim().toLocaleLowerCase()
  const selectedOption = useMemo(
    () => options.find((option) => option.value === value),
    [options, value]
  )
  const searchIndex = useMemo(() => options.map((option) => ({ option,
    text: [option.label, option.value, ...(option.keywords ?? [])].join(' ').toLocaleLowerCase(),
  })), [options])
  const filteredOptions = useMemo(() => normalizedSearch
    ? searchIndex.filter(({text}) => text.includes(normalizedSearch)).map(({option}) => option)
    : options, [normalizedSearch, options, searchIndex])
  const selectValue = useCallback((next: string) => {
    onValueChange(next)
    setOpen(false)
    setSearch('')
  }, [onValueChange])

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
        if (!nextOpen) setSearch('')
      }}
    >
      <PopoverTrigger asChild>
        <VestrySelectionTrigger
          id={id}
          contentId={contentId}
          open={open}
          disabled={disabled}
          ariaLabel={ariaLabel}
          label={selectedOption?.label}
          icon={selectedOption?.icon}
          placeholder={placeholder}
          triggerClassName={triggerClassName}
        />
      </PopoverTrigger>
      <VestrySelectionMenuContent
        id={contentId}
        align="start"
        side="bottom"
        sideOffset={6}
        className={cn(
          'w-[var(--radix-popover-trigger-width)] min-w-[210px] overflow-hidden pb-1 pt-1',
          contentClassName
        )}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        {() => <div className="flex max-h-[min(20rem,var(--radix-popover-content-available-height,20rem))] flex-col">
          <VestrySelectionMenuSearchInput
            autoFocus
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={searchPlaceholder}
            aria-label={searchPlaceholder}
          />
          <div className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide">
            {filteredOptions.length > 0 ? (
              filteredOptions.map((option) => (
                <SelectionOptionRow key={option.value} option={option} className="mx-0 w-full"
                  selected={option.value === value} onSelectValue={selectValue} />
              ))
            ) : (
              <p className="px-2 py-3 text-[12px] text-subtle">{emptyText}</p>
            )}
          </div>
        </div>}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

export function VestrySelectionMenuSeparator({ className }: { className?: string } = {}) {
  return <div className={cn('mt-2 mb-2.5 h-px bg-surface-pressed/80', className)} />
}

/** Root-menu cascade row: Label · value › (keeps root visible; submenu flies out) */
export function VestrySelectionMenuNavRow({
  label,
  icon,
  value,
  active = false,
  onSelect,
  onHover,
  className,
  ...buttonProps
}: {
  label: string
  icon?: ReactNode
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
        '-mx-2 flex h-8 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] transition-colors focus-visible:bg-accent/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
        active ? 'bg-accent/90' : 'hover:bg-accent/90',
        className
      )}
      onClick={onSelect}
      onMouseEnter={onHover}
      {...buttonProps}
    >
      {icon != null ? (
        <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
          {icon}
        </span>
      ) : null}
      <span className="shrink-0 text-foreground">{label}</span>
      <span className="min-w-0 flex-1 truncate text-right text-subtle">{value}</span>
      <ChevronRight className="size-3.5 shrink-0 text-subtle" strokeWidth={1.75} aria-hidden />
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
  anchorElement,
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
  /** Option row this flyout belongs to. Keeps the panel aligned while the root scrolls. */
  anchorElement?: HTMLElement | null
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
      const flipReachPx = cascadeStackInsetPx(flipColumns - 1) + panelRect.width

      let nextSide = side
      if (side === 'right') {
        if (parentRect.right + flipReachPx > vw - margin) {
          if (parentRect.left - flipReachPx >= margin) nextSide = 'left'
        }
      } else if (parentRect.left - flipReachPx < margin) {
        if (parentRect.right + flipReachPx <= vw - margin) nextSide = 'right'
      }

      // A selection-owned flyout follows the actual option row. `style.top`
      // remains the fallback for static cascades whose rows have fixed offsets.
      let viewportTop = anchorElement?.getBoundingClientRect().top ?? parentRect.top + preferredTop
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
    if (anchorElement) resizeObserver.observe(anchorElement)
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      resizeObserver.disconnect()
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
    // Prefer ResizeObserver over `children` so parent re-renders (new element
    // identities) do not rebind listeners or force side-state updates.
  }, [anchorElement, flipColumns, preferredTop, side, viewportMargin])

  const { top: StyleTop, maxHeight: StyleMaxHeight, ...restStyle } = style ?? {}
  void StyleTop
  void StyleMaxHeight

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
        'absolute z-50 w-[210px] overflow-y-auto overscroll-contain border border-border/90 bg-background dark:bg-popover px-3 pt-2.5 pb-1 text-foreground shadow-[0_1px_2px_rgba(0,0,0,calc(0.05*var(--shadow-strength))),0_14px_36px_rgba(0,0,0,calc(0.12*var(--shadow-strength)))]',
        vestrySelectionMenuRadiusClassName,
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
      className="-mx-2 mb-1 flex h-7 w-[calc(100%+1rem)] items-center gap-1 rounded-[10px] px-2 text-left text-[13px] font-normal leading-4 tracking-[calc(-0.01em+var(--vestry-font-tracking-adjustment,0em))] text-subtle transition-colors hover:bg-muted/90 hover:text-secondary-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
    >
      <ChevronLeft className="size-3.5 shrink-0" strokeWidth={1.75} aria-hidden />
      <span>{children}</span>
    </button>
  )
}

/** Context activation uses Base UI; all visual geometry belongs to the selection menu. */
export function VestryContextMenuContent({
	children,
	className,
}: { children: ReactNode; className?: string }) {
	return (
		<ContextMenu.Portal>
			<ContextMenu.Positioner className="z-50" sideOffset={4}>
				<ContextMenu.Popup
					className={cn(
						vestrySelectionMenuShellClassName,
						"min-w-60 py-1 outline-none",
						className,
					)}
				>
					{children}
				</ContextMenu.Popup>
			</ContextMenu.Positioner>
		</ContextMenu.Portal>
	);
}

export function VestryContextMenuItem(
	props: ComponentProps<typeof ContextMenu.Item>,
) {
	return (
		<ContextMenu.Item
			{...props}
			className={cn(
				vestrySelectionMenuOptionClassName,
				"cursor-default data-[highlighted]:bg-accent data-[disabled]:opacity-40 [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-muted-foreground",
				typeof props.className === "string" && props.className,
			)}
		/>
	);
}

export function VestryContextMenuSubTrigger(
	props: ComponentProps<typeof ContextMenu.SubmenuTrigger>,
) {
	return (
		<ContextMenu.SubmenuTrigger
			{...props}
			className={cn(
				vestrySelectionMenuOptionClassName,
				"cursor-default data-[highlighted]:bg-accent data-[popup-open]:bg-accent [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-muted-foreground",
				typeof props.className === "string" && props.className,
			)}
		/>
	);
}
