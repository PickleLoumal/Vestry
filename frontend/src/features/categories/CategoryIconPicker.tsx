import { effectiveIconAppearance, supportsSingleIconColor, useIconAppearance } from '@/components/icons/iconAppearance'
import { useIconStyle } from '@/components/icons/iconStylePreference'
import { updateIconAppearanceDelays } from '@/components/icons/iconAppearanceMotion'
import { useEffect, useMemo, useState, type CSSProperties } from 'react'
import { useNavigate } from 'react-router'
import './category-icon-picker.css'
import { vestrySelectionMenuRadiusClassName } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { CategoryColorPicker } from './CategoryColorPicker'
import { defaultColorForName } from './categoryTree'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { VestryIcon } from '@/components/icons/VestryIcon'
import { VESTRY_ICON_CATALOG } from '@/components/icons/vestryIconCatalog'
import { CategoryIconPreview, parseCategoryIconKey, defaultCategoryIcon } from './categoryIcons'

const selectableIcons = VESTRY_ICON_CATALOG.filter(icon => !icon.historical)
const iconTileClassName = 'flex aspect-square w-full items-center justify-center rounded-lg transition-colors hover:bg-control-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring'
const iconsById = new Map(selectableIcons.map(icon => [icon.id, icon]))
const iconSearchIndex = selectableIcons.map(icon => ({ icon,
  text: `${icon.label} ${icon.id} ${icon.displayGroup}`.toLowerCase(),
}))

function readRecentIcons(): string[] {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem('vestry_recent_category_icons') ?? '[]')
      return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string').slice(0, 10) : []
    } catch { return [] }
}

export function CategoryIconPicker({
  value,
  name,
  disabled,
  onChange,
  color,
  onColorChange,
}: {
  value?: string | null
  name: string
  color?: string | null
  onColorChange?: (color: string) => void
  disabled?: boolean
  onChange: (key: string | null) => void
}) {
  const navigate = useNavigate()
  const appearance = useIconAppearance()
  const iconStyle = useIconStyle()
  const canEditColor = iconStyle === 'classic' || supportsSingleIconColor(
    effectiveIconAppearance(appearance, parseCategoryIconKey(value) ?? defaultCategoryIcon(name)).mode
  )
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [scrollElement, setScrollElement] = useState<HTMLDivElement | null>(null)
  const [canScrollDown, setCanScrollDown] = useState(false)
  const [canScrollUp, setCanScrollUp] = useState(false)
  const [recent, setRecent] = useState<string[]>(readRecentIcons)
  function selectIcon(id: string) {
    const next = [id, ...recent.filter((item) => item !== id)].slice(0, 10)
    setRecent(next)
    try { localStorage.setItem('vestry_recent_category_icons', JSON.stringify(next)) } catch { /* Optional history. */ }
    onChange(`vestry:${id}`)
    setOpen(false)
    setQuery('')
  }
  function updateFade(element: HTMLDivElement) {
    updateIconAppearanceDelays(element)
    setCanScrollUp(element.scrollTop > 1)
    setCanScrollDown(element.scrollHeight - element.clientHeight - element.scrollTop > 1)
  }
  useEffect(() => {
    if (!scrollElement) return
    scrollElement.scrollTop = 0
    updateFade(scrollElement)
    const observer = new ResizeObserver(() => updateFade(scrollElement))
    observer.observe(scrollElement)
    if (scrollElement.firstElementChild) observer.observe(scrollElement.firstElementChild)
    return () => observer.disconnect()
  }, [scrollElement, query])
  const search = query.trim().toLowerCase()
  const icons = useMemo(() => search
    ? iconSearchIndex.filter(({text}) => text.includes(search)).map(({icon}) => icon)
    : selectableIcons, [search])
  const selectedIcon = parseCategoryIconKey(value)

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (next) setRecent(readRecentIcons())
        if (!next) setQuery('')
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label={`Change icon for ${name || 'category'}`}
          className="mr-1.5 flex size-4 shrink-0 items-center justify-center rounded-md outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        >
          <CategoryIconPreview iconKey={value} name={name} color={color} />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className={cn("w-[416px] max-w-[calc(100vw-24px)] overflow-hidden p-2 pt-3", vestrySelectionMenuRadiusClassName)}
        aria-label="Choose category icon"
      >
        <div className="mb-2 flex items-center gap-1.5">
          <VestrySearchInput
            label="Search icons"
            placeholder="Filter…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onClear={() => setQuery('')}
            containerClassName="min-w-0 flex-1"
            className="h-8 text-xs focus-visible:border-border"
          />
          <button type="button" aria-label="Choose random icon" title="Choose random icon"
            className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            disabled={!icons.length}
            onClick={() => { if (icons.length) selectIcon(icons[Math.floor(Math.random() * icons.length)].id) }}>
            <VestryIcon name="ui_shuffle" size={16} />
          </button>
          {onColorChange ? canEditColor ? (
            <CategoryColorPicker
              value={color ?? defaultColorForName(name)}
              disabled={disabled}
              onChange={onColorChange}
              markerClassName="size-4"
              triggerClassName="mr-0 size-8 rounded-lg border border-border hover:bg-muted"
            />
          ) : (
            <button
              type="button"
              aria-label="Customize icons in settings"
              title="Customize icons in settings"
              disabled={disabled}
              className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              onClick={() => {
                setOpen(false)
                setQuery('')
                navigate('/settings/icons')
              }}
            >
              <VestryIcon name="settings" size={16} />
            </button>
          ) : null}
        </div>
        <div
          ref={setScrollElement}
          onScroll={(event) => updateFade(event.currentTarget)}
          data-icon-picker-scroll
          style={{ '--category-icon-color': color ?? defaultColorForName(name) } as CSSProperties}
          data-bottom-fade={canScrollDown}
          data-top-fade={canScrollUp}
          className="max-h-[min(320px,50vh)] overflow-y-auto overscroll-contain px-1 pb-2 scrollbar-hide"
        >
          <div>
            {!search && recent.some((id) => iconsById.has(id as typeof selectableIcons[number]['id'])) ? (
              <section aria-label="Recent icons">
                <p className="px-1 pt-2 pb-1.5 text-xs font-medium text-muted-foreground">Recent</p>
                <div className="grid grid-cols-10 gap-0.5">
                  {recent.map((id) => {
                    const icon = iconsById.get(id as typeof selectableIcons[number]['id'])
                    return icon ? (
                      <button data-icon-tile key={id} type="button" aria-label={`Recent: ${icon.label}`} title={icon.label}
                        className={iconTileClassName}
                        onClick={() => selectIcon(id)}>
                        <VestryIcon usage="category" name={icon.id} size={24} monochromeColor="var(--category-icon-color)" />
                      </button>
                    ) : null
                  })}
                </div>
              </section>
            ) : null}
            <p className="px-1 pt-2 pb-1.5 text-xs font-medium text-muted-foreground">Icons</p>
            <div className="grid grid-cols-10 gap-0.5">
              {icons.map((icon) => (
                <button data-icon-tile key={icon.id} type="button"
                  aria-label={`${icon.label}${icon.parentId ? ' (Mist blue)' : ''}`}
                  title={icon.label}
                  aria-pressed={selectedIcon === icon.id}
                  className={iconTileClassName}
                  onClick={() => selectIcon(icon.id)}>
                  <VestryIcon usage="category" name={icon.id} size={24} monochromeColor="var(--category-icon-color)" />
                </button>
              ))}
            </div>
            {icons.length === 0 ? <p className="py-6 text-center text-sm text-muted-foreground">No icons found</p> : null}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}
