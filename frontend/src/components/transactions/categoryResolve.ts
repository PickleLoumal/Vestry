import type { AppIconComponent } from '@/components/icons/AppIcons'
import { getVestryCategoryIcon } from '@/features/categories/categoryIcons'
import type { CategoryRecord } from '@/features/categories/types'
import type { TransactionResponse } from './types'

import { getCategoryIcon, splitCategoryPath } from './categoryUi'

export type TransactionCategoryRecord = Pick<CategoryRecord, 'id' | 'icon_key' | 'color'> &
  Partial<Pick<CategoryRecord, 'name' | 'full_path'>>

export type TransactionCategoryPresentation = {
  name: string
  label: string | null
  iconKey: string | null | undefined
  color: string | null | undefined
}

/** Current category identity wins over transaction snapshots, including explicit icon resets. */
export function resolveTransactionCategory(
  transaction: Pick<
    TransactionResponse,
    'category_id' | 'category_path' | 'category_name' | 'category' | 'category_icon_key'
  >,
  category?: TransactionCategoryRecord | null
): TransactionCategoryPresentation {
  const current = category?.id === transaction.category_id ? category : undefined
  const path = splitCategoryPath(
    current?.full_path ||
      current?.name ||
      transaction.category_path ||
      transaction.category_name ||
      transaction.category
  )
  return {
    name: current?.name || path?.child || path?.parent || '',
    label: path ? [path.parent, path.child].filter(Boolean).join(' · ') : null,
    iconKey: current ? current.icon_key : transaction.category_icon_key,
    color: current?.color || null,
  }
}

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
