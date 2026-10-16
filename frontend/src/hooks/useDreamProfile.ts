/**
 * Current-user Dream-profile hooks.
 *
 * Dream execution now uses the shared Chat/Automation runtime. This module
 * intentionally owns only profile and profile-signal APIs.
 */

import { userClient, userFetch } from '@/lib/userClient'
import type {
  DreamProfileComparisonResponse,
  DreamProfileReadStateUpdate,
  DreamProfileResponse,
  DreamProfileStatusResponse,
  DreamProfileWriteRequest,
} from '@/shared/api/generated/model'
import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

const MEMORY_BASE = '/memory'

export type { DreamProfileResponse }

export type DreamProfileWriteArgs = DreamProfileWriteRequest

export const dreamKeys = {
  all: ['memory'] as const,
  dream: () => [...dreamKeys.all, 'dream'] as const,
  dreamProfile: (userId?: string | null) =>
    [...dreamKeys.dream(), 'profile', userId ?? null] as const,
  dreamStatus: (userId?: string | null) =>
    [...dreamKeys.dream(), 'status', userId ?? null] as const,
  dreamComparison: (
    userId: string | null,
    headRevisionId: string | null,
    baseRevisionId: string | null
  ) => [...dreamKeys.dream(), 'comparison', userId, headRevisionId, baseRevisionId] as const,
}

export function dreamProfileQueryOptions(userId: string | null, options?: { enabled?: boolean }) {
  return queryOptions({
    queryKey: dreamKeys.dreamProfile(userId),
    queryFn: () => userClient.get<DreamProfileResponse>(`${MEMORY_BASE}/dream/profile`),
    enabled: (options?.enabled ?? true) && Boolean(userId),
    retry: 3,
    staleTime: 10_000,
    refetchOnMount: 'always',
  })
}

export function useDreamProfile(userId: string | null, options?: { enabled?: boolean }) {
  return useQuery(dreamProfileQueryOptions(userId, options))
}

export function useDreamProfileStatus(
  userId: string | null,
  options?: { enabled?: boolean; refetchInterval?: number | false }
) {
  const requestedRefetchInterval = options?.refetchInterval ?? 15_000
  return useQuery({
    queryKey: dreamKeys.dreamStatus(userId),
    queryFn: () =>
      userClient.get<DreamProfileStatusResponse>(`${MEMORY_BASE}/dream/profile/status`),
    enabled: (options?.enabled ?? true) && Boolean(userId),
    staleTime: 10_000,
    retry: 3,
    refetchInterval: requestedRefetchInterval,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
  })
}

export function useDreamProfileComparison(
  userId: string | null,
  params: {
    headRevisionId: string | null
    baseRevisionId?: string | null
  },
  options?: { enabled?: boolean }
) {
  return useQuery({
    queryKey: dreamKeys.dreamComparison(
      userId,
      params.headRevisionId,
      params.baseRevisionId ?? null
    ),
    queryFn: () => {
      const query = new URLSearchParams()
      if (params.headRevisionId) query.set('head_revision_id', params.headRevisionId)
      if (params.baseRevisionId) query.set('base_revision_id', params.baseRevisionId)
      return userClient.get<DreamProfileComparisonResponse>(
        `${MEMORY_BASE}/dream/profile/compare?${query.toString()}`
      )
    },
    enabled: (options?.enabled ?? true) && Boolean(userId) && Boolean(params.headRevisionId),
    retry: 3,
    staleTime: Number.POSITIVE_INFINITY,
  })
}

export function useMarkDreamProfileSeen(userId: string | null) {
  const qc = useQueryClient()
  const statusKey = dreamKeys.dreamStatus(userId)
  return useMutation({
    mutationFn: (payload: DreamProfileReadStateUpdate) =>
      userFetch<DreamProfileStatusResponse>(`${MEMORY_BASE}/dream/profile/read-state`, {
        method: 'PUT',
        body: payload,
      }),
    onMutate: async (payload) => {
      await qc.cancelQueries({ queryKey: statusKey })
      const previous = qc.getQueryData<DreamProfileStatusResponse>(statusKey)
      if (previous?.current_revision_id === payload.through_revision_id) {
        qc.setQueryData<DreamProfileStatusResponse>(statusKey, {
          ...previous,
          last_seen_revision_id: previous.current_revision_id,
          last_seen_revision_no: previous.current_revision_no,
          has_unseen_changes: false,
        })
      }
      return { previous }
    },
    onError: (_error, _payload, context) => {
      if (context?.previous) qc.setQueryData(statusKey, context.previous)
    },
    onSuccess: (status) => {
      qc.setQueryData(statusKey, status)
    },
  })
}

export function useDreamProfileWrite() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: DreamProfileWriteArgs) =>
      userFetch<DreamProfileResponse>(`${MEMORY_BASE}/dream/profile`, {
        method: 'PATCH',
        body: payload,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: dreamKeys.dream() })
    },
  })
}
