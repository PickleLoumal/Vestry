import { defaultColorForName } from './categoryTree'
import { useIconStyle } from '@/components/icons/iconStylePreference'
import { getCategoryIcon } from '@/components/transactions/categoryUi'
import { LEGACY_CATEGORY_ICON_KEYS } from './legacyCategoryIconKeys'
import { VESTRY_ICON_CATALOG, type VestryIconName } from '@/components/icons/vestryIconCatalog'
import { VestryIcon } from '@/components/icons/VestryIcon'
import type { AppIconComponent } from '@/components/icons/AppIcons'
import { forwardRef, memo } from 'react'

const ids = new Set<string>(VESTRY_ICON_CATALOG.map((icon) => icon.id))
export function parseCategoryIconKey(key?: string | null): VestryIconName | null {
  const id = key?.startsWith('vestry:')
    ? key.slice(7)
    : key
      ? (LEGACY_CATEGORY_ICON_KEYS[key] ?? key)
      : key
  return id && ids.has(id) ? (id as VestryIconName) : null
}

const names: Record<string, VestryIconName> = {
  教育培训: 'education_development',
  美容美发: 'beauty_haircare',
  话费: 'telephone_handset',
  转出: 'fin_exchange',
  '电动车 / 骑行': 'sport_cycling',
  AI: 'ui_brain',
  影音娱乐: 'entertainment',
  效率: 'ui_clock',
  日用百货: 'shopping',
  生活服务: 'household_care',
  数码电器: 'electronics',
  文化休闲: 'entertainment',
  医疗健康: 'medical_care',
  转账红包: 'red_envelope',
  住房: 'housing',
  房租: 'rent',
  餐饮: 'food',
  购物: 'shopping',
  交通: 'travel',
  工资: 'salary_wages',
  收入: 'sources',
  旅行: 'travel',
  健康: 'health_wellbeing',
  身体: 'health_wellbeing',
  学习: 'education_development',
  礼物: 'gifts',
  社交: 'social',
  红包: 'red_envelope',
  订阅: 'subscriptions',
  'App 订阅': 'subscriptions',
}
// Resolve names once instead of scanning the full catalog for each menu row.
const defaultIconsByName = new Map<string, VestryIconName>()
for (const icon of VESTRY_ICON_CATALOG) {
  if (icon.historical) continue
  for (const key of [icon.label.toLowerCase(), icon.id]) {
    if (!defaultIconsByName.has(key)) defaultIconsByName.set(key, icon.id)
  }
}
export function defaultCategoryIcon(name: string): VestryIconName {
  return names[name] ?? defaultIconsByName.get(name.toLowerCase()) ?? 'other'
}

export const CategoryIconPreview = memo(function CategoryIconPreview({ iconKey, name, size = 24, color }: { iconKey?: string | null; name: string; size?: number; color?: string | null }) {
  const style = useIconStyle()
  const id = parseCategoryIconKey(iconKey)
  if (style === 'classic') {
    const ClassicIcon = getCategoryIcon(name)
    return <ClassicIcon size={size} style={{ color: color ?? defaultColorForName(name) }} strokeWidth={1.7} data-classic-category-icon />
  }
  return <VestryIcon usage="category" name={id ?? defaultCategoryIcon(name)} size={size} monochromeColor={color ?? defaultColorForName(name)} />
})

const components = new Map<VestryIconName, AppIconComponent>()
/** SVG adapter preserves the existing category renderer's app icon props and refs. */
export function getVestryCategoryIcon(key: string): AppIconComponent | null {
  const name = parseCategoryIconKey(key)
  if (!name) return null
  let component = components.get(name)
  if (!component) {
    component = forwardRef<SVGSVGElement, React.ComponentProps<AppIconComponent>>(
      function CategoryGlyph(
        {
          size = 20,
          strokeWidth: _strokeWidth,
          absoluteStrokeWidth: _absoluteStrokeWidth,
          children,
          ...props
        },
        ref
      ) {
        const style = useIconStyle()
        if (style === 'classic') {
          const ClassicIcon = getCategoryIcon(VESTRY_ICON_CATALOG.find((icon) => icon.id === name)?.label ?? name)
          return <ClassicIcon {...props} ref={ref} size={size} />
        }
        return (
          <VestryIcon {...props} usage="category" ref={ref} name={name} size={size} mode="multicolor" monochromeColor={props.color ?? props.style?.color}>
            {children}
          </VestryIcon>
        )
      }
    )
    components.set(name, component)
  }
  return component
}
