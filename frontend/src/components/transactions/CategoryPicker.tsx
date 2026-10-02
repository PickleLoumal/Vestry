import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
} from '@/components/ui/vestry-selection-menu'
import type { CategoryRecord, CategoryType } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { Layers01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type ButtonHTMLAttributes,
  type ChangeEvent,
  type ReactElement,
  cloneElement,
  forwardRef,
  isValidElement,
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

type CategoryCascadeGroup = { parent: CategoryRecord; items: CategoryRecord[] }

type CategoryPickerModel = {
  groups: CategoryCascadeGroup[]
  rootLeaves: CategoryRecord[]
  categories: CategoryRecord[]
}

const ROW_CLASS = 'mx-0 w-full'
const CATEGORY_TYPES: Array<{ value: CategoryType; label: string }> = [
  { value: 'expense', label: 'Expense' },
  { value: 'income', label: 'Income' },
]
const CASCADE_ROW_HEIGHT_PX = 32

function compareCategories(a: CategoryRecord, b: CategoryRecord): number {
  const sortOrder =
    (a.sort_order ?? Number.MAX_SAFE_INTEGER) - (b.sort_order ?? Number.MAX_SAFE_INTEGER)
  if (sortOrder !== 0) return sortOrder
  return (a.full_path || a.name).localeCompare(b.full_path || b.name, 'zh-Hans')
}

function buildCategoryPickerModel(categories: CategoryRecord[]): CategoryPickerModel {
  const categoryById = new Map(categories.map((category) => [category.id, category]))
  const groups = new Map<string, CategoryCascadeGroup>()
  const rootLeaves: CategoryRecord[] = []

  for (const category of categories) {
    const parent = category.parent_id ? categoryById.get(category.parent_id) : null
    if (!parent) {
      if (category.is_leaf) rootLeaves.push(category)
      else groups.set(category.id, groups.get(category.id) ?? { parent: category, items: [] })
      continue
    }
    const group = groups.get(parent.id) ?? { parent, items: [] }
    group.items.push(category)
    groups.set(parent.id, group)
  }

  return {
    groups: Array.from(groups.values())
      .map((group) => ({
        ...group,
        items: group.items.sort(compareCategories),
      }))
      .sort((a, b) => compareCategories(a.parent, b.parent)),
    rootLeaves: rootLeaves.sort(compareCategories),
    categories: [...categories].sort(compareCategories),
  }
}

function categoryLabel(category: CategoryRecord, fullPath = false): string {
  if (fullPath) return category.full_path || category.name
  return category.name || category.full_path
}

const DefaultCategoryTrigger = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & {
    label: string
    previousValue?: string
    category?: CategoryRecord
    value?: string | null
    open: boolean
  }
>(({ label, value, previousValue, category, open, disabled, className, ...buttonProps }, ref) => (
  <button
    ref={ref}
    type="button"
    aria-label={`${label}: ${value || `Choose ${label.toLowerCase()}`}`}
    {...buttonProps}
    disabled={disabled}
    className={cn(
      "relative inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 text-[12px] text-zinc-500 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)] after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-['']",
      'transition-[color,background-color,box-shadow,transform,max-width] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-zinc-50/70 hover:text-zinc-900 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_rgba(0,0,0,0.04)] active:scale-[0.96] motion-reduce:transition-none',
      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 focus-visible:ring-offset-1',
      open
        ? 'min-w-max max-w-none shrink-0 bg-zinc-50/80 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.1),0_2px_5px_rgba(0,0,0,0.05)]'
        : 'min-w-0 max-w-[min(10.5rem,100%)]',
      'aria-invalid:outline aria-invalid:outline-1 aria-invalid:outline-red-500/40 aria-invalid:outline-offset-2',
      disabled && 'cursor-not-allowed opacity-50',
      className
    )}
  >
    {category ? (
      <CategoryTreeMarker color={category.color || defaultColorForName(category.name)} group={!category.is_leaf} />
    ) : (
      <HugeiconsIcon icon={Layers01Icon} size={14} strokeWidth={1.7} className="shrink-0" aria-hidden />
    )}
    {previousValue ? (
      <del title={previousValue} className="min-w-0 truncate text-zinc-400 decoration-zinc-300">
        {previousValue}
      </del>
    ) : null}
    <span
      className={cn(
        value && 'font-medium text-zinc-800',
        open ? 'whitespace-nowrap' : 'min-w-0 truncate'
      )}
    >
      {value || label}
    </span>
  </button>
))
DefaultCategoryTrigger.displayName = 'DefaultCategoryTrigger'

/** Stable row — skips re-render when only another group's cascade is active. */
const CategoryOption = memo(function CategoryOption({
  category,
  id,
  label,
  selected,
  onSelectId,
  onHoverOption,
  className,
}: {
  category: CategoryRecord
  id: string
  label: string
  selected: boolean
  onSelectId: (id: string) => void
  onHoverOption: () => void
  /** Root list uses ROW_CLASS; cascade omits so Option keeps default bleed. */
  className?: string
}) {
  const onSelect = useCallback(() => onSelectId(id), [id, onSelectId])
  return (
    <VestrySelectionMenuOption
      className={className}
      icon={<CategoryTreeMarker color={category.color || defaultColorForName(category.name)} group={!category.is_leaf} />}
      label={label}
      selected={selected}
      onMouseEnter={onHoverOption}
      onSelect={onSelect}
    />
  )
})

const CategoryGroupNavRow = memo(function CategoryGroupNavRow({
  category,
  groupId,
  label,
  value,
  active,
  onSelectGroup,
  onHoverGroup,
  className,
}: {
  category: CategoryRecord
  groupId: string
  label: string
  value: string
  active: boolean
  onSelectGroup: (groupId: string) => void
  onHoverGroup: (groupId: string) => void
  className?: string
}) {
  const onSelect = useCallback(() => onSelectGroup(groupId), [groupId, onSelectGroup])
  const onHover = useCallback(() => onHoverGroup(groupId), [groupId, onHoverGroup])
  return (
    <VestrySelectionMenuNavRow
      data-category-group={groupId}
      icon={<CategoryTreeMarker color={category.color || defaultColorForName(category.name)} group />}
      className={className}
      label={label}
      value={value}
      active={active}
      onSelect={onSelect}
      onHover={onHover}
    />
  )
})

const CategoryCascadePanel = memo(function CategoryCascadePanel({
  group,
  selectedIds,
  topPx,
  onSelectId,
  onMouseEnter,
  onMouseLeave,
  stackIndex = 0,
  fullPathLabels = true,
}: {
  group: CategoryCascadeGroup
  selectedIds: ReadonlySet<string>
  topPx: number
  onSelectId: (id: string) => void
  onMouseEnter: () => void
  onMouseLeave: () => void
  stackIndex?: number
  fullPathLabels?: boolean
}) {
  const title = group.parent.name || group.parent.full_path
  return (
    <VestrySelectionMenuCascade
      side="right"
      stackIndex={stackIndex}
      style={{ top: topPx }}
      aria-label={`Choose ${title} category`}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
    >
      <VestrySelectionMenuLabel>{title}</VestrySelectionMenuLabel>
      <CategoryOption
        id={group.parent.id}
        category={group.parent}
        label={categoryLabel(group.parent, true)}
        selected={selectedIds.has(group.parent.id)}
        onSelectId={onSelectId}
        onHoverOption={onMouseEnter}
      />
      {group.items.map((category) => (
        <CategoryOption
          key={category.id}
          id={category.id}
          category={category}
          label={categoryLabel(category, fullPathLabels)}
          selected={selectedIds.has(category.id)}
          onSelectId={onSelectId}
          onHoverOption={onMouseEnter}
        />
      ))}
    </VestrySelectionMenuCascade>
  )
})

export function CategoryPicker({
  previousValue,
  value,
  values,
  categories,
  onValueChange,
  onValuesChange,
  disabled,
  invalid = false,
  trigger,
  allowClear = true,
  hierarchy = 'group',
  searchable = true,
}: {
  value: string
  values?: string[]
  previousValue?: string
  categories: CategoryRecord[]
  onValueChange?: (value: string) => void
  /** Providing this callback enables category multi-selection without closing the menu. */
  onValuesChange?: (values: string[]) => void
  disabled?: boolean
  invalid?: boolean
  /** Custom trigger (PopoverTrigger asChild). Defaults to the add-transaction category chip. */
  trigger?: ReactElement
  /** Show the "No category" clear row. Defaults to true (add-transaction behavior). */
  allowClear?: boolean
  /** Transaction filters begin with Expense/Income before parent and child categories. */
  hierarchy?: 'group' | 'type-group'
  searchable?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null)
  const [activeType, setActiveType] = useState<CategoryType | null>(null)
  const [cascadeTopPx, setCascadeTopPx] = useState(0)
  const shellRef = useRef<HTMLDivElement>(null)
  const cascadeLeaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const onValueChangeRef = useRef(onValueChange)
  onValueChangeRef.current = onValueChange

  const model = useMemo(() => buildCategoryPickerModel(categories), [categories])
  const selectedIds = useMemo(() => new Set(values ?? (value ? [value] : [])), [value, values])

  const selectedLabel = useMemo(() => {
    if (selectedIds.size > 1) return `${selectedIds.size} selected`
    const selected = categories.find((category) => selectedIds.has(category.id))
    return selected?.full_path || selected?.name
  }, [categories, selectedIds])

  const normalizedSearch = search.trim().toLocaleLowerCase()

  const searchResults = useMemo(() => {
    if (!normalizedSearch) return null
    return model.categories.filter((category) =>
      `${category.full_path || category.name} ${category.name}`
        .toLocaleLowerCase()
        .includes(normalizedSearch)
    )
  }, [model, normalizedSearch])

  const activeGroup = useMemo(() => {
    if (activeGroupId == null) return null
    return model.groups.find((group) => group.parent.id === activeGroupId) ?? null
  }, [model, activeGroupId])
  const activeTypeGroups = useMemo(
    () =>
      activeType ? model.groups.filter((group) => group.parent.type === activeType) : model.groups,
    [activeType, model.groups]
  )
  const activeTypeRootLeaves = useMemo(
    () =>
      activeType
        ? model.rootLeaves.filter((category) => category.type === activeType)
        : model.rootLeaves,
    [activeType, model.rootLeaves]
  )

  /** O(1) selected category labels for group NavRows. */
  const selectedLabelByGroupId = useMemo(() => {
    if (selectedIds.size === 0) return null
    const map = new Map<string, string>()
    for (const group of model.groups) {
      if (selectedIds.has(group.parent.id)) {
        map.set(group.parent.id, categoryLabel(group.parent))
        continue
      }
      const children = group.items.filter((item) => selectedIds.has(item.id))
      if (children.length === 1) map.set(group.parent.id, categoryLabel(children[0]))
      if (children.length > 1) map.set(group.parent.id, `${children.length} selected`)
    }
    return map
  }, [model, selectedIds])

  // Open is hover-intent (delay); close is immediate. An invisible bridge spans
  // the L1→L2 gap so the pointer never "leaves" the shell while crossing it.
  const cancelCascadeTimer = useCallback(() => {
    if (cascadeLeaveTimerRef.current != null) {
      clearTimeout(cascadeLeaveTimerRef.current)
      cascadeLeaveTimerRef.current = null
    }
  }, [])

  const cancelCascadeLeave = cancelCascadeTimer

  const commitCascade = useCallback((groupId: string | null) => {
    setActiveGroupId((current) => (current === groupId ? current : groupId))
  }, [])

  const clearCascade = useCallback(() => {
    cancelCascadeTimer()
    commitCascade(null)
  }, [cancelCascadeTimer, commitCascade])

  const showCascade = useCallback(
    (groupId: string) => {
      cancelCascadeTimer()
      // Fast vertical scrubbing re-schedules; only a paused hover mounts the flyout.
      cascadeLeaveTimerRef.current = setTimeout(() => {
        cascadeLeaveTimerRef.current = null
        commitCascade(groupId)
      }, 90)
    },
    [cancelCascadeTimer, commitCascade]
  )

  useEffect(() => () => cancelCascadeTimer(), [cancelCascadeTimer])

  const closePicker = useCallback(() => {
    setOpen(false)
    setSearch('')
    cancelCascadeLeave()
    setActiveGroupId(null)
    setActiveType(null)
  }, [cancelCascadeLeave])

  const selectLeaf = useCallback(
    (categoryId: string) => {
      if (onValuesChange) {
        onValuesChange(
          selectedIds.has(categoryId)
            ? [...selectedIds].filter((id) => id !== categoryId)
            : [...selectedIds, categoryId]
        )
        return
      }
      onValueChangeRef.current?.(categoryId)
      closePicker()
    },
    [closePicker, onValuesChange, selectedIds]
  )

  const clearCategory = useCallback(() => {
    if (onValuesChange) {
      onValuesChange([])
      return
    }
    onValueChangeRef.current?.('')
    closePicker()
  }, [closePicker, onValuesChange])

  const handleOpenChange = useCallback(
    (nextOpen: boolean) => {
      setOpen(nextOpen)
      if (!nextOpen) {
        setSearch('')
        cancelCascadeLeave()
        setActiveGroupId(null)
        setActiveType(null)
      }
    },
    [cancelCascadeLeave]
  )

  const openGroup = useCallback(
    (groupId: string) => {
      cancelCascadeLeave()
      setActiveGroupId((current) => (current === groupId ? null : groupId))
    },
    [cancelCascadeLeave]
  )

  const handleSearchChange = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      setSearch(event.target.value)
      clearCascade()
    },
    [clearCascade]
  )

  // Align the flyout to the visible NavRow; skip setState when top is unchanged.
  useLayoutEffect(() => {
    if (!open || !activeGroupId || !shellRef.current) {
      setCascadeTopPx((prev) => (prev === 0 ? prev : 0))
      return
    }
    const shell = shellRef.current
    const row = shell.querySelector<HTMLElement>(`[data-category-group="${activeGroupId}"]`)
    if (!row) {
      setCascadeTopPx((prev) => (prev === 0 ? prev : 0))
      return
    }
    const next = Math.round(row.getBoundingClientRect().top - shell.getBoundingClientRect().top)
    setCascadeTopPx((prev) => (prev === next ? prev : next))
  }, [activeGroupId, open])

  const triggerNode =
    trigger && isValidElement(trigger) ? (
      cloneElement(trigger as ReactElement<{ disabled?: boolean }>, {
        disabled: disabled || (trigger.props as { disabled?: boolean }).disabled,
      })
    ) : (
      <DefaultCategoryTrigger
        label="Category"
        previousValue={previousValue}
        value={selectedLabel}
        category={selectedIds.size === 1 ? categories.find((category) => selectedIds.has(category.id)) : undefined}
        open={open}
        aria-invalid={invalid}
        disabled={disabled}
      />
    )

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>{triggerNode}</PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        avoidCollisions
        collisionPadding={12}
        className="z-[60] w-[210px] overflow-visible pt-1 pb-1"
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
      >
        <div
          ref={shellRef}
          className="relative flex max-h-[min(20rem,var(--radix-popover-content-available-height,20rem))] flex-col [contain:layout]"
          onMouseLeave={clearCascade}
        >
          {searchable ? (
            <VestrySelectionMenuSearchInput
              value={search}
              onChange={handleSearchChange}
              onMouseEnter={clearCascade}
              placeholder="Search categories…"
              aria-label="Search categories"
            />
          ) : null}

          {/*
            Scrollport bleeds to the shell edges (-mx-3) then re-pads (px-1).
            Options drop their default -mx-2 bleed so overflow-y cannot clip the
            hover wash against the card sides.
          */}
          <div
            className="-mx-3 min-h-0 flex-1 overflow-y-auto overscroll-contain px-1 scrollbar-hide"
            onScroll={clearCascade}
          >
            {searchResults ? (
              searchResults.length === 0 ? (
                <p className="px-0.5 py-3 text-[12px] text-zinc-400">No categories found.</p>
              ) : (
                searchResults.map((category) => (
                  <CategoryOption
                    key={category.id}
                    id={category.id}
                    category={category}
                    label={categoryLabel(category, true)}
                    selected={selectedIds.has(category.id)}
                    onSelectId={selectLeaf}
                    onHoverOption={clearCascade}
                    className={ROW_CLASS}
                  />
                ))
              )
            ) : hierarchy === 'type-group' ? (
              <>
                {CATEGORY_TYPES.map((option) => {
                  const selectedForType = categories.filter(
                    (category) => category.type === option.value && selectedIds.has(category.id)
                  )
                  const selected = selectedForType[0]
                  return (
                    <VestrySelectionMenuNavRow
                      key={option.value}
                      className={ROW_CLASS}
                      label={option.label}
                      value={
                        selectedForType.length > 1
                          ? `${selectedForType.length} selected`
                          : selected
                            ? categoryLabel(selected)
                            : ''
                      }
                      active={activeType === option.value}
                      onSelect={() => {
                        setActiveType((current) => (current === option.value ? null : option.value))
                        setActiveGroupId(null)
                      }}
                      onHover={() => {
                        setActiveType(option.value)
                        setActiveGroupId(null)
                      }}
                    />
                  )
                })}
              </>
            ) : (
              <>
                {allowClear ? (
                  <VestrySelectionMenuOption
                    className={ROW_CLASS}
                    label="No category"
                    selected={selectedIds.size === 0}
                    onMouseEnter={clearCascade}
                    onSelect={clearCategory}
                  />
                ) : null}
                {model.rootLeaves.map((category) => (
                  <CategoryOption
                    key={category.id}
                    id={category.id}
                    category={category}
                    label={categoryLabel(category, true)}
                    selected={selectedIds.has(category.id)}
                    onSelectId={selectLeaf}
                    onHoverOption={clearCascade}
                    className={ROW_CLASS}
                  />
                ))}
                {model.groups.map((group) => (
                  <CategoryGroupNavRow
                    key={group.parent.id}
                    groupId={group.parent.id}
                    category={group.parent}
                    label={group.parent.name || group.parent.full_path}
                    value={selectedLabelByGroupId?.get(group.parent.id) ?? ''}
                    active={activeGroupId === group.parent.id}
                    onSelectGroup={openGroup}
                    onHoverGroup={showCascade}
                    className={ROW_CLASS}
                  />
                ))}
              </>
            )}
          </div>

          {hierarchy === 'group' && activeGroup && !normalizedSearch ? (
            <>
              {/* Hits the ml-4 gap so shell mouseleave does not fire mid-crossing. */}
              <div className="absolute inset-y-0 left-full w-4" aria-hidden />
              <CategoryCascadePanel
                group={activeGroup}
                selectedIds={selectedIds}
                topPx={cascadeTopPx}
                onSelectId={selectLeaf}
                onMouseEnter={cancelCascadeLeave}
                onMouseLeave={clearCascade}
              />
            </>
          ) : null}

          {hierarchy === 'type-group' && activeType && !normalizedSearch ? (
            <>
              <div className="absolute inset-y-0 left-full w-4" aria-hidden />
              <VestrySelectionMenuCascade
                side="right"
                reserveColumns={activeGroup ? 2 : 1}
                style={{
                  top:
                    Math.max(
                      0,
                      CATEGORY_TYPES.findIndex((option) => option.value === activeType)
                    ) * CASCADE_ROW_HEIGHT_PX,
                }}
              >
                <VestrySelectionMenuLabel>
                  {CATEGORY_TYPES.find((option) => option.value === activeType)?.label}
                </VestrySelectionMenuLabel>
                {activeTypeRootLeaves.map((category) => (
                  <CategoryOption
                    key={category.id}
                    id={category.id}
                    category={category}
                    label={categoryLabel(category, false)}
                    selected={selectedIds.has(category.id)}
                    onSelectId={selectLeaf}
                    onHoverOption={clearCascade}
                  />
                ))}
                {activeTypeGroups.map((group) => (
                  <CategoryGroupNavRow
                    key={group.parent.id}
                    groupId={group.parent.id}
                    category={group.parent}
                    label={group.parent.name || group.parent.full_path}
                    value={selectedLabelByGroupId?.get(group.parent.id) ?? ''}
                    active={activeGroupId === group.parent.id}
                    onSelectGroup={openGroup}
                    onHoverGroup={showCascade}
                  />
                ))}
              </VestrySelectionMenuCascade>

              {activeGroup ? (
                <CategoryCascadePanel
                  group={activeGroup}
                  selectedIds={selectedIds}
                  stackIndex={1}
                  topPx={cascadeTopPx}
                  fullPathLabels={false}
                  onSelectId={selectLeaf}
                  onMouseEnter={cancelCascadeLeave}
                  onMouseLeave={clearCascade}
                />
              ) : null}
            </>
          ) : null}
        </div>
      </VestrySelectionMenuContent>
    </Popover>
  )
}
