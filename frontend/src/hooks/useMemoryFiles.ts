import { userClient } from '@/lib/userClient'
import type {
  MemoryFileResponse,
  WikiCatalog,
  WikiDeletion,
  WikiOrganization,
  WikiPage,
  WikiPreferences,
  WikiRestoreInput,
  WikiWrite,
} from '@/shared/api/generated/model'
import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export type MemoryRestoreSnapshot = WikiRestoreInput
export type MemoryDeletionResponse = WikiDeletion

export function memoryWikiQueryOptions(userId: string | null) {
  return queryOptions({
    queryKey: ['memory-knowledge', userId],
    queryFn: ({ signal }) => userClient.get<WikiCatalog>('/memory/knowledge', { signal }),
    enabled: Boolean(userId),
    retry: false,
    refetchInterval: (query) =>
      ['waiting', 'updating'].includes(query.state.data?.state ?? '') ? 2000 : false,
  })
}

export function useMemoryWiki(userId: string | null) {
  return useQuery(memoryWikiQueryOptions(userId))
}

export function useMemoryEdit(userId: string | null) {
  const client = useQueryClient()
  return useMutation({
    mutationKey: ['memory-edit', userId],
    mutationFn: (change: {
      id?: string
      data?: WikiWrite
      rebuild?: boolean
      preferences?: WikiPreferences
      restore?: MemoryRestoreSnapshot
    }) => {
      if (change.preferences)
        return userClient.put('/memory/knowledge/preferences', change.preferences)
      if (change.rebuild) return userClient.post<WikiOrganization>('/memory/knowledge/rebuild')
      if (change.restore)
        return userClient.post<WikiPage>('/memory/knowledge-restore', change.restore)
      if (!change.data)
        return userClient.delete<MemoryDeletionResponse>(`/memory/knowledge/${change.id}`)
      return change.id
        ? userClient.put<WikiPage>(`/memory/knowledge/${change.id}`, change.data)
        : userClient.post<WikiPage>('/memory/knowledge', change.data)
    },
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ['memory-knowledge', userId] }),
        client.invalidateQueries({ queryKey: ['global-search', userId] }),
      ]),
  })
}

export function useMemoryFile(
  userId: string | null,
  path: string | null,
  start?: number,
  end?: number
) {
  return useQuery({
    queryKey: ['memory-file', userId, path, start, end],
    queryFn: ({ signal }) => {
      const query = new URLSearchParams({ path: path ?? '' })
      if (start) query.set('line_offset', String(start))
      if (end && start) query.set('max_lines', String(end - start + 1))
      return userClient.get<MemoryFileResponse>(`/memory/file?${query}`, { signal })
    },
    enabled: Boolean(userId && path),
    retry: false,
  })
}
