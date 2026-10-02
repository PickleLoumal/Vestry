import { userClient, UserApiError } from '@/lib/userClient'
import type { ListOutput, MemoryFileResponse } from '@/shared/api/generated/model'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'

export function useMemoryFiles(userId: string | null, path: string) {
  return useInfiniteQuery({
    queryKey: ['memory-files', userId, path],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => {
      const query = new URLSearchParams({ path, max_results: '20' })
      if (pageParam !== null) query.set('cursor', pageParam)
      return userClient.get<ListOutput>(`/memory/files?${query}`, { signal })
    },
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    enabled: Boolean(userId),
    retry: false,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    refetchInterval: 15_000,
  })
}

export function useMemoryFile(userId: string | null, path: string | null) {
  return useQuery({
    queryKey: ['memory-file', userId, path],
    queryFn: ({ signal }) => {
      const query = new URLSearchParams({ path: path! })
      return userClient.get<MemoryFileResponse>(`/memory/file?${query}`, { signal })
    },
    enabled: Boolean(userId && path),
    retry: false,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    refetchInterval: 15_000,
  })
}

export const memoryNotFound = (error: unknown) =>
  error instanceof UserApiError && error.status === 404
