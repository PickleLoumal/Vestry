/**
 * Current-user curated-memory and Dream-profile hooks.
 *
 * Dream execution now uses the shared Chat/Automation runtime. This module
 * intentionally owns only curated-memory, profile, and profile-signal APIs.
 */

import { UserApiError, userClient, userFetch } from '@/lib/userClient'
import type {
  CreateCuratedRequest,
  CreateCuratedResponse,
  CuratedMemoryListResponse,
  CuratedMemoryUsersResponse,
  DreamProfileComparisonResponse,
  DreamProfileReadStateUpdate,
  DreamProfileResponse,
  DreamProfileStatusResponse,
  DreamProfileWriteRequest,
  EditCuratedRequest,
  EditCuratedResponse,
  SupersedeChainResponse,
} from '@/shared/api/generated/model'
import type { components } from '@/shared/api/schema'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

const MEMORY_BASE = '/memory'

type ProfileSignalsAuditResponse = components['schemas']['ProfileSignalsAuditResponse']

export type { DreamProfileResponse }

export type DreamProfileWriteArgs = DreamProfileWriteRequest

export const curatedKeys = {
  all: ['memory'] as const,
  list: (params: { memory_type?: string | null; limit?: number | null }) =>
    [...curatedKeys.all, 'list', params.memory_type ?? null, params.limit ?? null] as const,
  users: () => [...curatedKeys.all, 'users'] as const,
  history: (memoryId: string) => [...curatedKeys.all, 'history', memoryId] as const,
  dream: () => [...curatedKeys.all, 'dream'] as const,
  dreamProfile: (userId?: string | null) =>
    [...curatedKeys.dream(), 'profile', userId ?? null] as const,
  dreamStatus: (userId?: string | null) =>
    [...curatedKeys.dream(), 'status', userId ?? null] as const,
  dreamComparison: (
    userId: string | null,
    headRevisionId: string | null,
    baseRevisionId: string | null
  ) => [...curatedKeys.dream(), 'comparison', userId, headRevisionId, baseRevisionId] as const,
  profileSignals: (params: { limit?: number }) =>
    [...curatedKeys.all, 'profile-signals', params.limit ?? null] as const,
}

function buildQuery(params: object): string {
  const usp = new URLSearchParams()
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value === null || value === undefined || value === '') continue
    usp.append(key, String(value))
  }
  const qs = usp.toString()
  return qs ? `?${qs}` : ''
}

function isCuratedMemoryDisabled(error: unknown): boolean {
  return error instanceof UserApiError && error.status === 409
}

export function shouldRetryMemoryQuery(failureCount: number, error: unknown): boolean {
  return !isCuratedMemoryDisabled(error) && failureCount < 3
}

export const shouldRetryDreamProfileStatus = shouldRetryMemoryQuery

export function dreamProfileStatusRefetchInterval(
  error: unknown,
  requestedInterval: number | false
): number | false {
  return isCuratedMemoryDisabled(error) ? false : requestedInterval
}

export function useCuratedList(
  params: { memory_type?: string | null; limit?: number | null },
  options?: { enabled?: boolean }
) {
  return useQuery({
    queryKey: curatedKeys.list({
      memory_type: params.memory_type,
      limit: params.limit,
    }),
    queryFn: () =>
      userClient.get<CuratedMemoryListResponse>(
        `${MEMORY_BASE}/curated${buildQuery({ memory_type: params.memory_type, limit: params.limit })}`
      ),
    enabled: options?.enabled ?? true,
    retry: shouldRetryMemoryQuery,
    staleTime: 10_000,
  })
}

export function useCuratedUsers(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.users(),
    queryFn: () => userClient.get<CuratedMemoryUsersResponse>('/admin/memory/users'),
    enabled: options?.enabled ?? true,
    staleTime: 30_000,
  })
}

export function useCuratedHistory(memoryId: string | null, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.history(memoryId ?? ''),
    queryFn: () => Promise.resolve({ chain: [] }) as Promise<SupersedeChainResponse>,
    enabled: (options?.enabled ?? true) && Boolean(memoryId),
  })
}

export function useDreamProfile(userId: string | null, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.dreamProfile(userId),
    queryFn: () => userClient.get<DreamProfileResponse>(`${MEMORY_BASE}/dream/profile`),
    enabled: (options?.enabled ?? true) && Boolean(userId),
    retry: shouldRetryMemoryQuery,
    staleTime: 10_000,
    refetchOnMount: 'always',
  })
}

export function useDreamProfileStatus(
  userId: string | null,
  options?: { enabled?: boolean; refetchInterval?: number | false }
) {
  const requestedRefetchInterval = options?.refetchInterval ?? 15_000
  return useQuery({
    queryKey: curatedKeys.dreamStatus(userId),
    queryFn: () =>
      userClient.get<DreamProfileStatusResponse>(`${MEMORY_BASE}/dream/profile/status`),
    enabled: (options?.enabled ?? true) && Boolean(userId),
    staleTime: 10_000,
    retry: shouldRetryMemoryQuery,
    refetchInterval: (query) =>
      dreamProfileStatusRefetchInterval(query.state.error, requestedRefetchInterval),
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
    queryKey: curatedKeys.dreamComparison(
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
    retry: shouldRetryMemoryQuery,
    staleTime: Number.POSITIVE_INFINITY,
  })
}

export function useMarkDreamProfileSeen(userId: string | null) {
  const qc = useQueryClient()
  const statusKey = curatedKeys.dreamStatus(userId)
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
      void qc.invalidateQueries({ queryKey: curatedKeys.dream() })
    },
  })
}

export function useProfileSignals(params: { limit?: number }, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.profileSignals(params),
    queryFn: () =>
      userClient.get<ProfileSignalsAuditResponse>(
        `${MEMORY_BASE}/profile-signals${buildQuery({ limit: params.limit })}`
      ),
    enabled: options?.enabled ?? true,
    retry: shouldRetryMemoryQuery,
    staleTime: 30_000,
  })
}

export interface CreateCuratedArgs {
  payload: CreateCuratedRequest
}

export function useCuratedCreate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ payload }: CreateCuratedArgs) =>
      userClient.post<CreateCuratedResponse>(`${MEMORY_BASE}/curated`, payload),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export interface EditCuratedArgs {
  memory_id: string
  payload: EditCuratedRequest
}

export function useCuratedEdit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ memory_id, payload }: EditCuratedArgs) =>
      userFetch<EditCuratedResponse>(`${MEMORY_BASE}/curated/${encodeURIComponent(memory_id)}`, {
        method: 'PATCH',
        body: payload,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export interface DeleteCuratedArgs {
  memory_id: string
  force?: boolean
}

export function useCuratedDelete() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ memory_id, force }: DeleteCuratedArgs) =>
      userFetch<{ deleted: boolean; memory_id: string }>(
        `${MEMORY_BASE}/curated/${encodeURIComponent(memory_id)}${buildQuery({ force })}`,
        { method: 'DELETE' }
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}
