import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { CategoryRecord } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { Layers02Icon, Tick02Icon } from '@hugeicons/core-free-icons'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  cloneElement,
  forwardRef,
  isValidElement,
  useMemo,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ComponentProps,
  type ReactElement,
} from 'react'

const POPOVER_CLASS =
  'z-[60] w-[min(22rem,calc(100vw-2rem))] overflow-hidden rounded-[16px] border border-zinc-100 bg-white p-0 shadow-[0_24px_65px_-34px_rgba(24,24,27,0.48)]'

type TransactionPickerPopoverContentProps = ComponentProps<typeof PopoverContent>

function TransactionPickerPopoverContent({
  className,
  onTouchMoveCapture,
  onWheelCapture,
  ...props
}: TransactionPickerPopoverContentProps) {
  return (
    <PopoverContent
      {...props}
      className={cn(POPOVER_CLASS, className)}
      onWheelCapture={(event) => {
        event.stopPropagation()
        onWheelCapture?.(event)
      }}
      onTouchMoveCapture={(event) => {
        event.stopPropagation()
        onTouchMoveCapture?.(event)
      }}
    />
  )
}

type CategoryCascadeGroup = { parent: CategoryRecord; items: CategoryRecord[] }

type CategoryPickerModel = {
  groups: CategoryCascadeGroup[]
  rootLeaves: CategoryRecord[]
  leaves: CategoryRecord[]
}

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
  const leaves: CategoryRecord[] = []

  for (const category of categories) {
    if (!category.is_leaf) continue
    leaves.push(category)
    const parent = category.parent_id ? categoryById.get(category.parent_id) : null
    if (!parent) {
      rootLeaves.push(category)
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
    leaves: leaves.sort(compareCategories),
  }
}

function CategoryLeafPickerItem({
  category,
  selectedId,
  showFullPath,
  onSelect,
}: {
  category: CategoryRecord
  selectedId: string
  showFullPath: boolean
  onSelect: (categoryId: string) => void
}) {
  const path = category.full_path || category.name

  return (
    <CommandItem
      value={`${path} ${category.name}`}
      aria-label={path}
      onSelect={() => onSelect(category.id)}
      className="min-h-10 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
    >
      <CategoryTreeMarker color={category.color || '#A1A1AA'} group={false} />
      <span className="min-w-0 flex-1 truncate text-[13px] text-zinc-800">
        {showFullPath ? path : category.name}
      </span>
      {category.id === selectedId ? (
        <HugeiconsIcon
          icon={Tick02Icon}
          size={14}
          strokeWidth={2}
          className="shrink-0 text-zinc-700"
          aria-label="Selected"
        />
      ) : null}
    </CommandItem>
  )
}

function CategoryCascadeItem({
  group,
  selectedId,
  open,
  onOpenChange,
  onSelect,
}: {
  group: CategoryCascadeGroup
  selectedId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onSelect: (categoryId: string) => void
}) {
  const submenuRef = useRef<HTMLDivElement>(null)
  const parentLabel = group.parent.full_path || group.parent.name

  const openAndFocusSubmenu = () => {
    onOpenChange(true)
    window.setTimeout(() => submenuRef.current?.focus(), 0)
  }

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverAnchor asChild>
        <CommandItem
          value={`${parentLabel} ${group.parent.name}`}
          aria-label={group.parent.name}
          aria-haspopup="listbox"
          aria-expanded={open}
          onFocus={() => onOpenChange(true)}
          onMouseEnter={() => onOpenChange(true)}
          onSelect={openAndFocusSubmenu}
          className="min-h-10 rounded-xl px-3 py-2 data-[selected='true']:bg-zinc-50"
        >
          <CategoryTreeMarker color={group.parent.color || '#A1A1AA'} group />
          <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-zinc-800">
            {group.parent.name}
          </span>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={13}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-400"
            aria-hidden
          />
        </CommandItem>
      </PopoverAnchor>
      <TransactionPickerPopoverContent
        align="start"
        side="right"
        sideOffset={8}
        collisionPadding={16}
        onOpenAutoFocus={(event) => event.preventDefault()}
        onCloseAutoFocus={(event) => event.preventDefault()}
        className="w-[min(20rem,calc(100vw-2rem))]"
      >
        <Command
          ref={submenuRef}
          loop
          tabIndex={0}
          aria-label={`Choose ${group.parent.name} subcategory`}
        >
          <CommandList className="max-h-72 touch-pan-y overscroll-contain p-1.5">
            <CommandGroup className="p-0">
              {group.items.map((category) => (
                <CategoryLeafPickerItem
                  key={category.id}
                  category={category}
                  selectedId={selectedId}
                  showFullPath={false}
                  onSelect={onSelect}
                />
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}

const DefaultCategoryTrigger = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & {
    label: string
    value?: string | null
    open: boolean
  }
>(({ label, value, open, disabled, className, ...buttonProps }, ref) => (
  <button
    ref={ref}
    type="button"
    aria-label={`${label}: ${value || `Choose ${label.toLowerCase()}`}`}
    {...buttonProps}
    disabled={disabled}
    className={cn(
      "relative inline-flex h-[26px] max-w-[16rem] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 text-[12px] text-zinc-500 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)] after:absolute after:-inset-y-[7px] after:inset-x-0 after:content-['']",
      'transition-[color,background-color,box-shadow,transform] duration-150 ease-out hover:bg-zinc-50/70 hover:text-zinc-900 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_rgba(0,0,0,0.04)] active:scale-[0.96]',
      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 focus-visible:ring-offset-1',
      open &&
        'bg-zinc-50/80 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.1),0_2px_5px_rgba(0,0,0,0.05)]',
      disabled && 'cursor-not-allowed opacity-50',
      className
    )}
  >
    <HugeiconsIcon icon={Layers02Icon} size={14} strokeWidth={1.7} className="shrink-0" aria-hidden />
    <span className={cn('truncate', value && 'font-medium text-zinc-800')}>{value || label}</span>
  </button>
))
DefaultCategoryTrigger.displayName = 'DefaultCategoryTrigger'

export function CategoryPicker({
  value,
  categories,
  onValueChange,
  disabled,
  trigger,
  allowClear = true,
}: {
  value: string
  categories: CategoryRecord[]
  onValueChange: (value: string) => void
  disabled?: boolean
  /** Custom trigger (PopoverTrigger asChild). Defaults to the add-transaction category chip. */
  trigger?: ReactElement
  /** Show the "No category" clear row. Defaults to true (add-transaction behavior). */
  allowClear?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null)
  const selected = categories.find((category) => category.is_leaf && category.id === value)
  const model = useMemo(() => buildCategoryPickerModel(categories), [categories])
  const normalizedSearch = search.trim().toLocaleLowerCase()
  const searchResults = normalizedSearch
    ? model.leaves.filter((category) =>
        `${category.full_path || category.name} ${category.name}`
          .toLocaleLowerCase()
          .includes(normalizedSearch)
      )
    : []

  const closePicker = () => {
    setOpen(false)
    setSearch('')
    setActiveGroupId(null)
  }

  const selectLeaf = (categoryId: string) => {
    onValueChange(categoryId)
    closePicker()
  }

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen)
    if (!nextOpen) {
      setSearch('')
      setActiveGroupId(null)
    }
  }

  const triggerNode =
    trigger && isValidElement(trigger) ? (
      cloneElement(trigger as ReactElement<{ disabled?: boolean }>, {
        disabled: disabled || (trigger.props as { disabled?: boolean }).disabled,
      })
    ) : (
      <DefaultCategoryTrigger
        label="Category"
        value={selected?.full_path || selected?.name}
        open={open}
        disabled={disabled}
      />
    )

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>{triggerNode}</PopoverTrigger>
      <TransactionPickerPopoverContent align="start" sideOffset={8}>
        <Command shouldFilter={false}>
          <CommandInput
            value={search}
            onValueChange={(nextSearch) => {
              setSearch(nextSearch)
              setActiveGroupId(null)
            }}
            placeholder="Search categories…"
            className="h-11 text-[13px]"
          />
          <CommandList className="max-h-80 touch-pan-y overscroll-contain p-1.5">
            <CommandEmpty className="py-8 text-[12px] text-zinc-400">
              No leaf categories found.
            </CommandEmpty>
            {normalizedSearch ? (
              <CommandGroup className="p-0">
                {searchResults.map((category) => (
                  <CategoryLeafPickerItem
                    key={category.id}
                    category={category}
                    selectedId={value}
                    showFullPath
                    onSelect={selectLeaf}
                  />
                ))}
              </CommandGroup>
            ) : (
              <CommandGroup className="p-0">
                {allowClear ? (
                  <CommandItem
                    value="No category"
                    onSelect={() => {
                      onValueChange('')
                      closePicker()
                    }}
                    className="h-10 rounded-xl px-3 data-[selected='true']:bg-zinc-50"
                  >
                    <span className="size-2 shrink-0 rounded-full border border-zinc-300" />
                    <span className="text-[13px] text-zinc-600">No category</span>
                    {!value ? (
                      <HugeiconsIcon
                        icon={Tick02Icon}
                        size={14}
                        strokeWidth={2}
                        className="ml-auto text-zinc-700"
                        aria-label="Selected"
                      />
                    ) : null}
                  </CommandItem>
                ) : null}
                {model.rootLeaves.map((category) => (
                  <CategoryLeafPickerItem
                    key={category.id}
                    category={category}
                    selectedId={value}
                    showFullPath
                    onSelect={selectLeaf}
                  />
                ))}
                {model.groups.map((group) => (
                  <CategoryCascadeItem
                    key={group.parent.id}
                    group={group}
                    selectedId={value}
                    open={activeGroupId === group.parent.id}
                    onOpenChange={(nextOpen) => setActiveGroupId(nextOpen ? group.parent.id : null)}
                    onSelect={selectLeaf}
                  />
                ))}
              </CommandGroup>
            )}
          </CommandList>
        </Command>
      </TransactionPickerPopoverContent>
    </Popover>
  )
}
