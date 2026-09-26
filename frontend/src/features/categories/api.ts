import { customFetch } from '@/shared/api'
import type { CategoryDeleteResponse, CategoryUndoDeleteRequest } from '@/shared/api'
import type {
  CategoryCreateInput,
  CategoryListResult,
  CategoryRecord,
  CategoryReorderItem,
  CategoryUpdateInput,
} from './types'

const CATEGORIES_BASE = '/categories'

function normalizeCategory(raw: unknown): CategoryRecord | null {
  if (!raw || typeof raw !== 'object') return null
  const row = raw as Record<string, unknown>
  if (typeof row.id !== 'string' || typeof row.name !== 'string') return null
  return {
    id: row.id,
    name: row.name,
    type: typeof row.type === 'string' ? row.type : 'expense',
    parent_id: typeof row.parent_id === 'string' ? row.parent_id : null,
    full_path: typeof row.full_path === 'string' ? row.full_path : row.name,
    depth: typeof row.depth === 'number' ? row.depth : 0,
    is_leaf: Boolean(row.is_leaf),
    is_budgetable: row.is_budgetable == null ? true : Boolean(row.is_budgetable),
    notes: typeof row.notes === 'string' ? row.notes : null,
    icon_key: typeof row.icon_key === 'string' ? row.icon_key : null,
    color: typeof row.color === 'string' ? row.color : null,
    sort_order: typeof row.sort_order === 'number' ? row.sort_order : 0,
    created_at: typeof row.created_at === 'string' ? row.created_at : null,
    transaction_count: typeof row.transaction_count === 'number' ? row.transaction_count : 0,
    last_applied_at: typeof row.last_applied_at === 'string' ? row.last_applied_at : null,
  }
}

export async function listCategories(): Promise<CategoryListResult> {
  const raw = await customFetch<unknown>(CATEGORIES_BASE, { method: 'GET' })
  const payload = raw as { items?: unknown[]; total?: number }
  const items = (payload.items ?? [])
    .map(normalizeCategory)
    .filter((item): item is CategoryRecord => item !== null)
  return { items, total: payload.total ?? items.length }
}

export async function createCategory(input: CategoryCreateInput): Promise<CategoryRecord> {
  const raw = await customFetch<unknown>(CATEGORIES_BASE, { method: 'POST', body: input })
  const item = normalizeCategory(raw)
  if (!item) throw new Error('Invalid create category response')
  return item
}

export async function updateCategory(
  categoryId: string,
  input: CategoryUpdateInput
): Promise<CategoryRecord> {
  const raw = await customFetch<unknown>(`${CATEGORIES_BASE}/${encodeURIComponent(categoryId)}`, {
    method: 'PATCH',
    body: input,
  })
  const item = normalizeCategory(raw)
  if (!item) throw new Error('Invalid update category response')
  return item
}

export async function deleteCategory(categoryId: string): Promise<string | null> {
  const result = await customFetch<CategoryDeleteResponse>(
    `${CATEGORIES_BASE}/${encodeURIComponent(categoryId)}`,
    {
      method: 'DELETE',
    }
  )
  return result.undo_token ?? null
}

export async function undoDeleteCategory(undoToken: string): Promise<void> {
  const body: CategoryUndoDeleteRequest = { undo_token: undoToken }
  await customFetch(`${CATEGORIES_BASE}/undo-delete`, {
    method: 'POST',
    body,
  })
}

export async function bulkDeleteCategories(categoryIds: string[]): Promise<number> {
  const raw = await customFetch<unknown>(`${CATEGORIES_BASE}/bulk-delete`, {
    method: 'POST',
    body: { category_ids: categoryIds },
  })
  const payload = raw as { deleted_count?: unknown }
  if (typeof payload.deleted_count !== 'number') {
    throw new Error('Invalid bulk delete category response')
  }
  return payload.deleted_count
}

export async function reorderCategories(items: CategoryReorderItem[]): Promise<CategoryListResult> {
  const raw = await customFetch<unknown>(`${CATEGORIES_BASE}/reorder`, {
    method: 'PATCH',
    body: { items },
  })
  const payload = raw as { items?: unknown[]; total?: number }
  const normalized = (payload.items ?? [])
    .map(normalizeCategory)
    .filter((item): item is CategoryRecord => item !== null)
  return { items: normalized, total: payload.total ?? normalized.length }
}
