import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api', () => ({ customFetch: apiMocks.customFetch }))

import { bulkDeleteCategories, deleteCategory, undoDeleteCategory } from './api'

describe('category API', () => {
  beforeEach(() => apiMocks.customFetch.mockReset())

  it('deletes a selection through the atomic bulk endpoint', async () => {
    apiMocks.customFetch.mockResolvedValue({ success: true, deleted_count: 2 })

    const deletedCount = await bulkDeleteCategories(['category-1', 'category-2'])

    expect(deletedCount).toBe(2)
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/categories/bulk-delete', {
      method: 'POST',
      body: { category_ids: ['category-1', 'category-2'] },
    })
  })

  it('passes the server removal receipt back to undo without reconstructing the category', async () => {
    apiMocks.customFetch.mockResolvedValueOnce({ success: true, undo_token: 'receipt' })
    const token = await deleteCategory('category-1')
    expect(token).toBe('receipt')
    if (!token) throw new Error('Missing removal receipt')
    await undoDeleteCategory(token)
    expect(apiMocks.customFetch).toHaveBeenLastCalledWith('/categories/undo-delete', {
      method: 'POST',
      body: { undo_token: 'receipt' },
    })
  })
})
