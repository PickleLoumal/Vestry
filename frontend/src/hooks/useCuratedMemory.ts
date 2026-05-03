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

import { adminClient, adminStreamFetch } from '@/lib/adminClient'
import type {
  AdminListCuratedMemoryAdminMemoryCuratedGetParams,
  CreateCuratedRequest,
  CreateCuratedResponse,
  CuratedMemoryListResponse,
  CuratedMemoryUsersResponse,
  EditCuratedRequest,
  EditCuratedResponse,
  SupersedeChainResponse,
} from '@/shared/api/generated/model'
import type { components } from '@/shared/api/schema'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

const ADMIN_BASE = '/admin/memory'
const DREAM_RUNS_BASE = `${ADMIN_BASE}/dream/runs`
const DREAM_TERMINAL_EVENTS = new Set(['run_completed', 'run_failed', 'run_cancelled'])

type DreamRunListResponse = components['schemas']['DreamRunListResponse']
type DreamRunCreateResponse = components['schemas']['DreamRunCreateResponse']
type DreamRunStatusResponse = components['schemas']['DreamRunStatusResponse']
type DreamRunCancelResponse = components['schemas']['DreamRunCancelResponse']
type ProfileSignalsAuditResponse = components['schemas']['ProfileSignalsAuditResponse']
export type DreamRunSummary = components['schemas']['DreamRunSummary']

export interface DreamRunsParams {
  user_id?: string | null
  limit?: number
  status?: string | null
}

export interface DreamRunCreateArgs {
  user_id?: string | null
  force?: boolean
  retry_of_run_id?: string | null
}

export interface DreamRunCancelArgs {
  runId: string
  reason?: string | null
}

export interface DreamRunEventItem {
  run_id: string
  seq: number
  event: string
  phase?: string | null
  message: string
  payload: Record<string, unknown>
  created_at: string
}

export interface DreamRunEventHandlers {
  onEvent?: (event: DreamRunEventItem) => void
  onTerminal?: (event: DreamRunEventItem) => void
  onErrorFrame?: (payload: unknown) => void
  onParseError?: (error: Error, rawFrame: string) => void
}

export interface DreamRunEventOptions {
  afterSeq?: number | null
  signal?: AbortSignal
}

export interface DreamRunEventSubscription {
  abort: () => void
  done: Promise<void>
}

// ─── Query keys ──────────────────────────────────────────────────────────────

export const curatedKeys = {
  all: ['admin', 'curated'] as const,
  users: () => [...curatedKeys.all, 'users'] as const,
  list: (params: { user_id?: string | null; memory_type?: string | null }) =>
    [...curatedKeys.all, 'list', params.user_id ?? null, params.memory_type ?? null] as const,
  history: (memoryId: string) => [...curatedKeys.all, 'history', memoryId] as const,
  dream: () => [...curatedKeys.all, 'dream'] as const,
  dreamRuns: (params: DreamRunsParams) =>
    [
      ...curatedKeys.dream(),
      'runs',
      params.user_id ?? null,
      params.limit ?? null,
      params.status ?? null,
    ] as const,
  dreamRunStatus: (runId: string) => [...curatedKeys.dream(), 'status', runId] as const,
  profileSignals: (params: { user_id?: string | null; limit?: number }) =>
    [...curatedKeys.all, 'profile-signals', params.user_id ?? null, params.limit ?? null] as const,
}

// ─── URL helpers ─────────────────────────────────────────────────────────────

function buildQuery(params: object): string {
  const usp = new URLSearchParams()
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value === null || value === undefined || value === '') continue
    usp.append(key, String(value))
  }
  const qs = usp.toString()
  return qs ? `?${qs}` : ''
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function parseDreamRunEvent(raw: unknown): DreamRunEventItem | null {
  if (!isRecord(raw)) return null
  if (
    typeof raw.run_id !== 'string' ||
    typeof raw.seq !== 'number' ||
    !Number.isInteger(raw.seq) ||
    typeof raw.event !== 'string' ||
    typeof raw.message !== 'string' ||
    typeof raw.created_at !== 'string'
  ) {
    return null
  }
  const phase = typeof raw.phase === 'string' || raw.phase === null ? raw.phase : null
  const payload = isRecord(raw.payload) ? raw.payload : {}
  return {
    run_id: raw.run_id,
    seq: raw.seq,
    event: raw.event,
    phase,
    message: raw.message,
    payload,
    created_at: raw.created_at,
  }
}

function parseSseFrame(frame: string): { eventName: string; data: string } | null {
  let eventName = 'message'
  const data: string[] = []
  for (const line of frame.split(/\r?\n/)) {
    if (!line || line.startsWith(':')) continue
    const separatorIndex = line.indexOf(':')
    const field = separatorIndex === -1 ? line : line.slice(0, separatorIndex)
    let value = separatorIndex === -1 ? '' : line.slice(separatorIndex + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') {
      eventName = value
    } else if (field === 'data') {
      data.push(value)
    }
  }
  if (data.length === 0) return null
  return { eventName, data: data.join('\n') }
}

function handleDreamSseFrame(frame: string, handlers: DreamRunEventHandlers) {
  const parsed = parseSseFrame(frame)
  if (!parsed) return
  if (parsed.eventName !== 'dream_run_event' && parsed.eventName !== 'error') return
  try {
    const payload = JSON.parse(parsed.data) as unknown
    if (parsed.eventName === 'error') {
      handlers.onErrorFrame?.(payload)
      return
    }
    const event = parseDreamRunEvent(payload)
    if (!event) {
      throw new Error('Invalid dream_run_event payload')
    }
    handlers.onEvent?.(event)
    if (DREAM_TERMINAL_EVENTS.has(event.event)) {
      handlers.onTerminal?.(event)
    }
  } catch (err) {
    handlers.onParseError?.(err instanceof Error ? err : new Error(String(err)), frame)
  }
}

async function readDreamEventStream(response: Response, handlers: DreamRunEventHandlers) {
  if (!response.body) return

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop() ?? ''
      for (const frame of frames) {
        handleDreamSseFrame(frame, handlers)
      }
    }
    buffer += decoder.decode()
    if (buffer.trim()) {
      handleDreamSseFrame(buffer, handlers)
    }
  } finally {
    reader.releaseLock()
  }
}

function anySignal(signals: AbortSignal[]): AbortSignal | undefined {
  const activeSignals = signals.filter(Boolean)
  if (activeSignals.length === 0) return undefined
  if (activeSignals.length === 1) return activeSignals[0]
  if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.any === 'function') {
    return AbortSignal.any(activeSignals)
  }
  const controller = new AbortController()
  const forwardAbort = (signal: AbortSignal) => {
    if (controller.signal.aborted) return
    controller.abort(signal.reason)
  }
  for (const signal of activeSignals) {
    if (signal.aborted) {
      forwardAbort(signal)
      break
    }
    signal.addEventListener('abort', () => forwardAbort(signal), { once: true })
  }
  return controller.signal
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

export function useDreamRuns(
  params: DreamRunsParams,
  options?: { enabled?: boolean; refetchInterval?: number | false }
) {
  return useQuery({
    queryKey: curatedKeys.dreamRuns(params),
    queryFn: () => adminClient.get<DreamRunListResponse>(`${DREAM_RUNS_BASE}${buildQuery(params)}`),
    enabled: (options?.enabled ?? true) && Boolean(params.user_id),
    staleTime: 5_000,
    refetchInterval: options?.refetchInterval,
  })
}

export function useActiveDreamRun(userId: string | null) {
  return useQuery({
    queryKey: curatedKeys.dreamRuns({ user_id: userId, limit: 1, status: 'active' }),
    queryFn: () =>
      adminClient.get<DreamRunListResponse>(
        `${DREAM_RUNS_BASE}${buildQuery({ user_id: userId, limit: 1, status: 'active' })}`
      ),
    enabled: Boolean(userId),
    refetchInterval: 10_000,
    staleTime: 5_000,
    select: (data): DreamRunSummary | null => data.runs[0] ?? null,
  })
}

export function useDreamRunStatus(
  runId: string | null,
  options?: { enabled?: boolean; refetchInterval?: number | false }
) {
  return useQuery({
    queryKey: curatedKeys.dreamRunStatus(runId ?? ''),
    queryFn: () =>
      adminClient.get<DreamRunStatusResponse>(
        `${DREAM_RUNS_BASE}/${encodeURIComponent(runId as string)}`
      ),
    enabled: (options?.enabled ?? true) && Boolean(runId),
    staleTime: 2_000,
    refetchInterval: options?.refetchInterval,
  })
}

export function useProfileSignals(
  params: { user_id?: string | null; limit?: number },
  options?: { enabled?: boolean }
) {
  return useQuery({
    queryKey: curatedKeys.profileSignals(params),
    queryFn: () =>
      adminClient.get<ProfileSignalsAuditResponse>(
        `${ADMIN_BASE}/profile-signals${buildQuery(params)}`
      ),
    enabled: (options?.enabled ?? true) && Boolean(params.user_id),
    staleTime: 30_000,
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

export function useDreamRunCreate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (params: DreamRunCreateArgs) =>
      adminClient.post<DreamRunCreateResponse>(`${DREAM_RUNS_BASE}${buildQuery(params)}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export function useDreamRunCancel() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ runId, reason }: DreamRunCancelArgs) =>
      adminClient.post<DreamRunCancelResponse>(
        `${DREAM_RUNS_BASE}/${encodeURIComponent(runId)}/cancel${buildQuery({ reason })}`
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.dream() })
    },
  })
}

// Backwards-compatible alias for the pre-observability button wiring. New UI
// should call `useDreamRunCreate` directly so the response envelope is explicit.
export const useDreamRun = useDreamRunCreate

export function subscribeDreamRunEvents(
  runId: string,
  handlers: DreamRunEventHandlers,
  options: DreamRunEventOptions = {}
): DreamRunEventSubscription {
  const controller = new AbortController()
  const signal = anySignal([controller.signal, ...(options.signal ? [options.signal] : [])])
  const url = `${DREAM_RUNS_BASE}/${encodeURIComponent(runId)}/events${buildQuery({
    after_seq: options.afterSeq,
  })}`
  const done = (async () => {
    const response = await adminStreamFetch(url, {
      method: 'GET',
      headers: { Accept: 'text/event-stream' },
      signal,
    })
    if (!response.ok) {
      throw new Error(`Dream run event stream failed with ${response.status}`)
    }
    await readDreamEventStream(response, handlers)
  })()

  return {
    abort: () => controller.abort(),
    done,
  }
}
