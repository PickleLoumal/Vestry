import { getVestryCategoryIcon } from '@/features/categories/categoryIcons'
import type { AppIconComponent } from '@/components/icons/AppIcons'

import { getCategoryIcon } from './categoryUi'

/** Resolve icon: persisted `icon_key` (Vestry ID or migrated legacy key) wins; else heuristic from label. */
export function resolveCategoryIcon(options: {
  iconKey?: string | null
  label?: string | null
}): AppIconComponent {
  const fromKey = options.iconKey?.trim()
  if (fromKey) {
    const resolved = getVestryCategoryIcon(fromKey)
    if (resolved) {
      return resolved
    }
  }
  return getCategoryIcon(options.label)
}
