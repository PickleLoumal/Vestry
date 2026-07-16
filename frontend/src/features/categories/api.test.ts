import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api', () => ({ customFetch: apiMocks.customFetch }))

import { bulkDeleteCategories } from './api'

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
})
