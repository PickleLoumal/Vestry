import type { LucideIcon } from 'lucide-react'

import { getLucideIconByName } from '@/lib/lucideIconRegistry'

import { getCategoryIcon } from './categoryUi'

/** Resolve icon: persisted `icon_key` (Lucide export name) wins; else heuristic from label. */
export function resolveCategoryIcon(options: {
  iconKey?: string | null
  label?: string | null
}): LucideIcon {
  const fromKey = options.iconKey?.trim()
  if (fromKey) {
    const resolved = getLucideIconByName(fromKey)
    if (resolved) {
      return resolved
    }
  }
  return getCategoryIcon(options.label)
}
