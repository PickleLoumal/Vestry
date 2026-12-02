import { type QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  bulkDeleteCategories,
  createCategory,
  deleteCategory,
  listCategories,
  reorderCategories,
  undoDeleteCategory,
  updateCategory,
} from './api'
import type { CategoryCreateInput, CategoryReorderItem, CategoryUpdateInput } from './types'

export const categoryKeys = {
  all: ['/categories'] as const,
  list: () => [...categoryKeys.all, 'list'] as const,
}

const categoryDerivedPaths = [
  '/categories',
  '/transactions',
  '/budgets',
  '/overview',
  '/subscriptions',
  '/installments',
] as const

export async function invalidateCategoryDerivedQueries(queryClient: QueryClient): Promise<void> {
  await queryClient.invalidateQueries({
    predicate: ({ queryKey }) => {
      const key = queryKey[0]
      if (typeof key !== 'string') return false
      const path = key.startsWith('/') ? key : `/${key}`
      return categoryDerivedPaths.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))
    },
  })
}

export function useCategories() {
  return useQuery({
    queryKey: categoryKeys.list(),
    queryFn: listCategories,
  })
}

export function useCreateCategory() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: CategoryCreateInput) => createCategory(input),
    onSuccess: async () => {
      await invalidateCategoryDerivedQueries(queryClient)
    },
  })
}

export function useUpdateCategory() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, input }: { id: string; input: CategoryUpdateInput }) =>
      updateCategory(id, input),
    onSuccess: async () => {
      await invalidateCategoryDerivedQueries(queryClient)
    },
  })
}

export function useDeleteCategory() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => deleteCategory(id),
    onSuccess: async () => {
      await invalidateCategoryDerivedQueries(queryClient)
    },
  })
}

export function useBulkDeleteCategories() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (ids: string[]) => bulkDeleteCategories(ids),
    onSuccess: async () => {
      await invalidateCategoryDerivedQueries(queryClient)
    },
  })
}

export function useUndoDeleteCategory() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: undoDeleteCategory,
    onSuccess: async () => {
      await invalidateCategoryDerivedQueries(queryClient)
    },
  })
}

export function useReorderCategories() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (items: CategoryReorderItem[]) => reorderCategories(items),
    onSuccess: async () => {
      await invalidateCategoryDerivedQueries(queryClient)
    },
  })
}
