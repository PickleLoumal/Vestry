/**
 * Curated Memory hooks (PR D)
 *
 * TanStack-Query layer over the cookie-session admin endpoints. We hand-roll
 * these instead of using the orval-generated React Query hooks because the
 * orval mutator (`customFetch`) is wired for bearer-token / single-user
 * scenarios — it does not include credentials, does not stamp the CSRF
 * header, and does not participate in the `admin:unauthorized` event flow.
 *
 * `adminClient` (see `src/lib/adminClient.ts`) handles all of that, so this
 * file is a thin React-Query adapter around it.
 *
 * Query keys are namespaced under `['admin', 'curated', ...]` and on every
 * mutation we invalidate the relevant subtree:
 *   - list / users / history are invalidated on create/edit/delete/dream
 *   - dream additionally invalidates everything under `['admin', 'curated']`
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { adminClient } from '@/lib/adminClient'
import type {
  AdminListCuratedMemoryAdminMemoryCuratedGetParams,
  AdminRunDreamAdminMemoryDreamPost200,
  AdminRunDreamAdminMemoryDreamPostParams,
  CreateCuratedRequest,
  CreateCuratedResponse,
  CuratedMemoryListResponse,
  CuratedMemoryUsersResponse,
  EditCuratedRequest,
  EditCuratedResponse,
  SupersedeChainResponse,
} from '@/shared/api/generated/model'

const ADMIN_BASE = '/admin/memory'

// ─── Query keys ──────────────────────────────────────────────────────────────

export const curatedKeys = {
  all: ['admin', 'curated'] as const,
  users: () => [...curatedKeys.all, 'users'] as const,
  list: (params: { user_id?: string | null; memory_type?: string | null }) =>
    [...curatedKeys.all, 'list', params.user_id ?? null, params.memory_type ?? null] as const,
  history: (memoryId: string) => [...curatedKeys.all, 'history', memoryId] as const,
}

// ─── URL helpers ─────────────────────────────────────────────────────────────

function buildQuery(params: Record<string, unknown>): string {
  const usp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === '') continue
    usp.append(key, String(value))
  }
  const qs = usp.toString()
  return qs ? `?${qs}` : ''
}

// ─── Queries ─────────────────────────────────────────────────────────────────

export function useCuratedUsers(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.users(),
    queryFn: () => adminClient.get<CuratedMemoryUsersResponse>(`${ADMIN_BASE}/users`),
    enabled: options?.enabled ?? true,
    staleTime: 30_000,
  })
}

export function useCuratedList(
  params: AdminListCuratedMemoryAdminMemoryCuratedGetParams,
  options?: { enabled?: boolean }
) {
  return useQuery({
    queryKey: curatedKeys.list({
      user_id: params.user_id,
      memory_type: params.memory_type,
    }),
    queryFn: () =>
      adminClient.get<CuratedMemoryListResponse>(`${ADMIN_BASE}/curated${buildQuery(params)}`),
    // Don't fire while caller hasn't picked a user yet.
    enabled: options?.enabled ?? Boolean(params.user_id),
    staleTime: 10_000,
  })
}

export function useCuratedHistory(memoryId: string | null, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.history(memoryId ?? ''),
    queryFn: () =>
      adminClient.get<SupersedeChainResponse>(
        `${ADMIN_BASE}/curated/${encodeURIComponent(memoryId as string)}/history`
      ),
    enabled: (options?.enabled ?? true) && Boolean(memoryId),
  })
}

// ─── Mutations ───────────────────────────────────────────────────────────────

export interface CreateCuratedArgs {
  user_id?: string | null
  payload: CreateCuratedRequest
}

export function useCuratedCreate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ user_id, payload }: CreateCuratedArgs) =>
      adminClient.post<CreateCuratedResponse>(
        `${ADMIN_BASE}/curated${buildQuery({ user_id })}`,
        payload
      ),
    onSuccess: () => {
      // The new row may push counts on the users summary, so invalidate
      // both queries unconditionally rather than poking at one entry.
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export interface EditCuratedArgs {
  memory_id: string
  user_id?: string | null
  payload: EditCuratedRequest
}

export function useCuratedEdit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ memory_id, user_id, payload }: EditCuratedArgs) =>
      adminClient.patch<EditCuratedResponse>(
        `${ADMIN_BASE}/curated/${encodeURIComponent(memory_id)}${buildQuery({ user_id })}`,
        payload
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export interface DeleteCuratedArgs {
  memory_id: string
  user_id?: string | null
  force?: boolean
}

export function useCuratedDelete() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ memory_id, user_id, force }: DeleteCuratedArgs) =>
      adminClient.delete<{ deleted: boolean; memory_id: string }>(
        `${ADMIN_BASE}/curated/${encodeURIComponent(memory_id)}${buildQuery({ user_id, force })}`
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export interface RunDreamArgs extends AdminRunDreamAdminMemoryDreamPostParams {}

export function useDreamRun() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (params: RunDreamArgs) =>
      adminClient.post<AdminRunDreamAdminMemoryDreamPost200>(
        `${ADMIN_BASE}/dream${buildQuery({ ...params })}`
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}
