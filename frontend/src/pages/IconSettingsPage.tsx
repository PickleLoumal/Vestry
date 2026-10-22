import { updateIconAppearanceDelays } from '@/components/icons/iconAppearanceMotion'
import { useEffect, useId, useRef, useState } from 'react'
import { LayoutGroup, motion, useReducedMotion } from 'framer-motion'
import { useTheme } from 'next-themes'
import { SettingsPage } from '@/components/settings/SettingsPage'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { CategoryColorPicker } from '@/features/categories/CategoryColorPicker'
import { VestryIcon } from '@/components/icons/VestryIcon'
import {
  VESTRY_ICON_CATALOG,
  type VestryIconName,
  type VestryIconMode,
} from '@/components/icons/vestryIconCatalog'
import {
  DEFAULT_ICON_APPEARANCE,
  ICON_GRADIENT_ANGLES,
  effectiveIconAppearance,
  saveIconAppearance,
  useIconAppearance,
  type IconAppearance,
  type IconAppearanceDocument,
  type IconRole,
} from '@/components/icons/iconAppearance'
import { useIconStyle } from '@/components/icons/iconStylePreference'
import {
  VestrySelection,
  vestrySelectionMenuRadiusClassName,
} from '@/components/ui/vestry-selection-menu'
import { Switch } from '@/components/ui/switch'
import { AppearanceStepSlider } from '@/components/ui/wealthsimple/AppearanceSliderParts.jsx'
import './icon-settings.css'

const modes: VestryIconMode[] = ['automatic', 'monochrome', 'hierarchical', 'palette', 'multicolor']
const groups = [...new Set(VESTRY_ICON_CATALOG.map((icon) => icon.displayGroup))]
const categoryIcons: Record<string, VestryIconName> = {
  all: 'ui_categories',
  home: 'housing',
  food_drink: 'food',
  transport: 'travel',
  care_health: 'health_wellbeing',
  lifestyle: 'lifestyle',
  finance: 'bank_financial_fees',
  technology: 'electronics',
  interface: 'ui_menu',
  media: 'music_note',
  weather: 'sun',
  sports: 'sport_running',
  landscape: 'landscape_structured_forest',
  beauty_personal_care: 'beauty_haircare',
  apparel: 'apparel_shirt',
}

const label = (value: string) => value === 'beauty_personal_care' ? 'Beauty' : value.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())

export function IconSettingsPage() {
  const saved = useIconAppearance()
  const { resolvedTheme } = useTheme()
  const [draft, setDraft] = useState<IconAppearanceDocument>(saved)
  const [selected, setSelected] = useState<VestryIconName>('housing')
  const [scope, setScope] = useState<'all' | 'selected'>('all')
  const [group, setGroup] = useState('all')
  const [search, setSearch] = useState('')
  const [previewTheme, setPreviewTheme] = useState<'light' | 'dark' | null>(null)
  const theme = previewTheme ?? (resolvedTheme === 'dark' ? 'dark' : 'light')
  const [message, setMessage] = useState('')
  const reducedMotion = useReducedMotion()
  const categoryTabsId = useId()
  const iconStyle = useIconStyle()
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved)
  const previousSaved = useRef(saved)
  // External saves refresh an untouched draft, never erase in-progress work.
  useEffect(() => {
    if (previousSaved.current !== saved) {
      const previous = previousSaved.current
      setDraft((current) =>
        JSON.stringify(current) === JSON.stringify(previous) ? saved : current
      )
      previousSaved.current = saved
    }
  }, [saved])
  const config =
    scope === 'all'
      ? (draft.defaults ?? DEFAULT_ICON_APPEARANCE)
      : effectiveIconAppearance(draft, selected)
  const selectedIcon = VESTRY_ICON_CATALOG.find((icon) => icon.id === selected)!
  const filtered = VESTRY_ICON_CATALOG.filter(
    (icon) =>
      (group === 'all' || icon.displayGroup === group) &&
      `${icon.id} ${icon.label} ${icon.displayGroup}`
        .toLowerCase()
        .includes(search.toLowerCase().trim())
  )
  function update(patch: Partial<IconAppearance>) {
    setMessage('')
    setDraft((current) =>
      scope === 'all'
        ? { ...current, defaults: { ...(current.defaults ?? DEFAULT_ICON_APPEARANCE), ...patch } }
        : {
            ...current,
            overrides: {
              ...current.overrides,
              [selected]: { ...effectiveIconAppearance(current, selected), ...patch },
            },
          }
    )
  }
  function color(role: IconRole, index: number, value: string) {
    const pair: [string, string] = [...config.colors[role]]
    pair[index] = value
    update({ customColors: true, colors: { ...config.colors, [role]: pair } })
  }
  const grid = useRef<HTMLDivElement>(null)
  function updateDelays() {
    const root = grid.current
    if (!root) return
    root.dataset.topFade = String(root.scrollTop > 1)
    root.dataset.bottomFade = String(root.scrollHeight - root.clientHeight - root.scrollTop > 1)
    updateIconAppearanceDelays(root)
  }
  useEffect(() => {
    if (grid.current) grid.current.scrollTop = 0
    updateDelays()
    const observer = new ResizeObserver(updateDelays)
    if (grid.current) observer.observe(grid.current)
    return () => observer.disconnect()
  }, [group, search])
  function save() {
    try {
      saveIconAppearance(draft)
      setMessage('')
    } catch {
      setMessage('Could not save. Your changes are still available to retry.')
    }
  }
  return (
    <SettingsPage
      title="Category icons"
      className="icon-settings-page"
      headerActions={
        <VestrySearchInput
          label="Search icons"
          placeholder="Search icons…"
          className="h-8"
          containerClassName="w-56 max-w-[50%] shrink-0"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          onClear={() => setSearch('')}
        />
      }
      wide
      footer={
        <>
          <output className="mr-auto self-center text-xs text-muted-foreground">
            {message || (dirty ? 'Unsaved changes' : '')}
          </output>
          <Button
            variant="ghost"
            disabled={!dirty}
            onClick={() => {
              setDraft(saved)
              setMessage('')
            }}
          >
            Discard
          </Button>
          <Button disabled={!dirty} onClick={save}>
            Save changes
          </Button>
        </>
      }
    >
      {iconStyle === 'classic' && (
        <p className="text-xs text-muted-foreground">
          Classic is active. Your Vestry edits will be available when you switch back.
        </p>
      )}
      <div className="icon-editor-layout">
        <LayoutGroup id={categoryTabsId}>
        <motion.nav layoutScroll aria-label="Icon categories" className="icon-editor-categories">
          {['all', ...groups].map((item) => (
            <Button
              variant="ghost"
              static
              type="button"
              key={item}
              aria-pressed={group === item}
              onClick={(event) => {
                setGroup(item)
                event.currentTarget.scrollIntoView?.({ behavior: reducedMotion ? 'instant' : 'smooth', block: 'nearest', inline: 'nearest' })
              }}
              className={cn(
                'icon-editor-category relative isolate flex h-8 min-h-8 shrink-0 select-none items-center gap-2 rounded-full border-0 px-3 py-1 text-[13px] font-medium capitalize transition-colors duration-150',
                group === item
                  ? 'bg-transparent text-foreground hover:bg-transparent'
                  : 'text-secondary-text hover:bg-surface-pressed/30 hover:text-foreground'
              )}
            >
              {group === item && (
                <motion.span
                  layoutId="category-pill"
                  aria-hidden
                  className="pointer-events-none absolute inset-0 -z-10 rounded-full bg-surface-pressed/50"
                  initial={false}
                  transition={reducedMotion ? { duration: 0 } : { type: 'spring', stiffness: 500, damping: 38 }}
                />
              )}
              <span className="flex min-w-0 items-center gap-2">
                <VestryIcon
                  name={categoryIcons[item] ?? 'ui_categories'}
                  size={16}
                  respectPreference={false}
                />
                <span className="truncate">{label(item)}</span>
              </span>
              <span className="text-xs text-muted-foreground">
                {item === 'all'
                  ? VESTRY_ICON_CATALOG.length
                  : VESTRY_ICON_CATALOG.filter((icon) => icon.displayGroup === item).length}
              </span>
            </Button>
          ))}
        </motion.nav>
        </LayoutGroup>
        <section className="icon-editor-library min-w-0" aria-label="Icon library preview">
          <div ref={grid} onScroll={updateDelays} className="icon-editor-grid">
            {filtered.map((icon) => (
              <Button
                variant="ghost"
                static
                type="button"
                data-icon-tile
                key={icon.id}
                aria-pressed={selected === icon.id}
                aria-label={icon.label}
                onClick={() => setSelected(icon.id)}
                className="icon-editor-tile h-[108px] whitespace-normal"
              >
                <VestryIcon
                  name={icon.id}
                  size={34}
                  respectPreference={false}
                  usage="category"
                  previewAppearance={effectiveIconAppearance(draft, icon.id)}
                />
                <span>{icon.label}</span>
                {draft.overrides[icon.id] && (
                  <span className="icon-editor-custom" aria-label="Customized" />
                )}
              </Button>
            ))}
            {!filtered.length && (
              <p className="col-span-full py-12 text-center text-sm text-muted-foreground">
                No icons found
              </p>
            )}
          </div>
        </section>
        <aside className="icon-editor-inspector" aria-label="Icon appearance editor">
          <div
            className={cn('icon-editor-preview', vestrySelectionMenuRadiusClassName)}
            data-preview-theme={theme}
          >
            <motion.div
              key={`${selected}-${config.mode}`}
              initial={reducedMotion ? false : { opacity: 0, scale: 0.98 }}
              animate={{ opacity: 1, scale: 1 }}
              transition={{ type: 'spring', stiffness: 1500, damping: 100 }}
            >
              <VestryIcon
                name={selected}
                size={64}
                respectPreference={false}
                appearance={theme}
                usage="category"
                previewAppearance={effectiveIconAppearance(draft, selected)}
              />
            </motion.div>
            <div className="flex items-center gap-4">
              {[16, 24, 32].map((size) => (
                <VestryIcon
                  key={size}
                  name={selected}
                  size={size}
                  respectPreference={false}
                  appearance={theme}
                  usage="category"
                  previewAppearance={effectiveIconAppearance(draft, selected)}
                />
              ))}
            </div>
          </div>
          <p className="text-center text-[13px] leading-5 font-medium">{selectedIcon.label}</p>
          <div className="icon-editor-field">
            <span>Preview appearance</span>
            <VestrySelection
              ariaLabel="Preview appearance"
              value={theme}
              onValueChange={(value) => setPreviewTheme(value as 'light' | 'dark')}
              triggerClassName="h-8 w-full"
              options={[
                { value: 'light', label: 'Light' },
                { value: 'dark', label: 'Dark' },
              ]}
            />
          </div>
          <div className="icon-editor-field">
            <span>Apply changes to</span>
            <VestrySelection
              ariaLabel="Apply changes to"
              value={scope}
              onValueChange={(value) => setScope(value as typeof scope)}
              options={[
                { value: 'all', label: 'All category icons' },
                { value: 'selected', label: 'Selected category icon' },
              ]}
              triggerClassName="h-8 w-full"
            />
          </div>
          {scope === 'all' && Object.keys(draft.overrides).length > 0 && (
            <p className="text-xs text-muted-foreground">
              Customized icons keep their individual appearance.
            </p>
          )}
          <div className="icon-editor-field">
            <span>Rendering mode</span>
            <VestrySelection
              ariaLabel="Rendering mode"
              value={config.mode}
              onValueChange={(value) => update({ mode: value as VestryIconMode })}
              options={modes.map((mode) => ({ value: mode, label: label(mode) }))}
              triggerClassName="h-8 w-full"
            />
          </div>
          <div className="icon-editor-field">
            <span>Paint</span>
            <VestrySelection
              ariaLabel="Paint"
              value={config.paint}
              onValueChange={(value) => update({ paint: value as IconAppearance['paint'] })}
              options={[
                { value: 'gradient', label: 'Gradient' },
                { value: 'solid', label: 'Solid' },
              ]}
              triggerClassName="h-8 w-full"
            />
          </div>
          <div className="flex items-center justify-between text-[13px] leading-5">
            <label htmlFor="icon-custom-colors">Custom colors</label>
            <Switch
              id="icon-custom-colors"
              checked={config.customColors}
              onCheckedChange={(checked) => update({ customColors: checked })}
            />
          </div>
          {config.customColors && (
            <div className="space-y-3">
              {(
                [
                  'primary',
                  ...(config.mode === 'monochrome' || config.mode === 'hierarchical'
                    ? []
                    : ['secondary', 'tertiary']),
                ] as IconRole[]
              ).map((role) => (
                <div key={role} className="flex items-center justify-between gap-2">
                  <span className="text-[13px] leading-5">{label(role)}</span>
                  <div className="flex gap-2">
                    {(config.paint === 'gradient' ? [0, 1] : [0]).map((index) => (
                      <div
                        key={index}
                        title={`${label(role)} ${index ? 'end' : 'start'}: ${config.colors[role][index]}`}
                        aria-label={`${label(role)} ${index ? 'end' : 'start'} color`}
                      >
                        <CategoryColorPicker
                          value={config.colors[role][index]}
                          onChange={(value) => color(role, index, value)}
                          triggerClassName="size-8"
                          markerClassName="size-4"
                        />
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
          {config.paint === 'gradient' && (
            <div className="icon-editor-field">
              <span>Gradient angle · {config.angle}°</span>
              <AppearanceStepSlider
                label="Gradient angle"
                scheme={resolvedTheme === 'dark' ? 'dark' : 'light'}
                steps={4}
                includeEndpoints
                valueText={`${config.angle}°`}
                value={ICON_GRADIENT_ANGLES.findIndex((angle) => angle === config.angle) + 1}
                onChange={(step) => update({ angle: ICON_GRADIENT_ANGLES[step - 1] })}
              />
            </div>
          )}
          <Button
            variant="ghost"
            size="sm"
            className="text-[13px] leading-5"
            onClick={() => {
              setDraft((current) => {
                if (scope === 'all') return { defaults: null, overrides: {} }
                const overrides = { ...current.overrides }
                delete overrides[selected]
                return { ...current, overrides }
              })
              setMessage('')
            }}
          >
            {scope === 'all' ? 'Restore all originals' : 'Use library appearance'}
          </Button>
        </aside>
      </div>
    </SettingsPage>
  )
}
