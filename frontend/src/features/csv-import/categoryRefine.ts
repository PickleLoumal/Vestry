import type { CategoryRecord } from '@/features/categories/types'
import type { CsvImportRowEntity } from './types'

/**
 * Subcategory refine is only meaningful when the assigned category is a
 * non-leaf parent in the ledger tree. Path length is not a signal — a leaf
 * like "交通" also has a single-segment path.
 *
 * Returns the direct leaf children of that parent (already type-scoped by
 * the caller via `categories`). Empty ⇒ no "Add subcategory" entry point.
 */
export function subcategoryRefineOptions(
  assigned: CsvImportRowEntity | null | undefined,
  categories: CategoryRecord[]
): CategoryRecord[] {
  const parentId = assigned?.id
  if (!parentId) return []

  const parent = categories.find((category) => category.id === parentId)
  if (!parent || parent.is_leaf) return []

  return categories.filter(
    (category) => category.parent_id === parentId && category.is_leaf
  )
}
