/**
 * Current-user Memory hooks.
 *
 * This module intentionally talks to `/memory/*`, not `/admin/memory/*`.
 * The server derives ownership from the authenticated current user, so callers
 * must not pass a switchable `user_id`.
 */

import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { dispatchUserUnauthorized, userClient, userFetch } from '@/lib/userClient'
import type {
  CreateCuratedRequest,
  CreateCuratedResponse,
  CuratedMemoryListResponse,
  CuratedMemoryUsersResponse,
  DreamProfilePatchItem,
  DreamProfilePatchRequest,
  DreamProfileResponse,
  EditCuratedRequest,
  EditCuratedResponse,
  SupersedeChainResponse,
} from '@/shared/api/generated/model'
import { getApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import type { components } from '@/shared/api/schema'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

const MEMORY_BASE = '/memory'
const DREAM_RUNS_BASE = `${MEMORY_BASE}/dream/runs`
const DREAM_TERMINAL_EVENTS = new Set(['run_completed', 'run_failed', 'run_cancelled'])

type DreamRunListResponse = components['schemas']['DreamRunListResponse']
type DreamRunCreateResponse = components['schemas']['DreamRunCreateResponse']
type DreamRunStatusResponse = components['schemas']['DreamRunStatusResponse']
type DreamRunCancelResponse = components['schemas']['DreamRunCancelResponse']
type ProfileSignalsAuditResponse = components['schemas']['ProfileSignalsAuditResponse']
export type DreamRunSummary = components['schemas']['DreamRunSummary']

export interface DreamStatusResponse {
  user_id: string
  enabled: boolean
  mode: string
  mode_options: string[]
  provider: 'xai' | 'gemini'
  provider_model: string
  model?: string | null
  min_hours: number
  min_sessions: number
  loop_interval_seconds: number
  last_consolidated_at?: string | null
  next_eligible_at?: string | null
  gate_status: string
  gate_detail?: string | null
  sessions_since_last: number
  inventory_size: number
  profile_candidate_count: number
  pending_signal_count: number
  pending_candidate_count: number
}

export type { DreamProfilePatchItem, DreamProfileResponse }

export type DreamProfilePatchArgs = DreamProfilePatchRequest & {
  patches: DreamProfilePatchItem[]
}

export interface DreamRunsParams {
  limit?: number
  status?: string | null
}

export interface DreamRunCreateArgs {
  force?: boolean
  retry_of_run_id?: string | null
}

export interface DreamPreferencesUpdateArgs {
  mode: string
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

export interface DreamRunEvidenceTransactionItem {
  id: string
  description: string
  amount?: string | null
  currency?: string | null
  type?: string | null
  date?: string | null
  account?: string | null
  category?: string | null
  tags: string[]
  source_signal_ids: string[]
}

export interface DreamRunEvidenceSessionItem {
  session_id: string
  interaction_id?: string | null
  title?: string | null
  query?: string | null
  response_summary?: string | null
  created_at?: string | null
  source_signal_ids: string[]
}

export interface DreamRunEvidenceResponse {
  run: DreamRunSummary
  events: DreamRunEventItem[]
  signals: Array<{
    id?: string | null
    signal_key: string
    signal_type: string
    source_kind: string
    source_id: string
    observed_at: string
    label: string
    metadata: Record<string, unknown>
    confidence: number
  }>
  transactions: DreamRunEvidenceTransactionItem[]
  sessions: DreamRunEvidenceSessionItem[]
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
  dreamRuns: (params: DreamRunsParams) =>
    [...curatedKeys.dream(), 'runs', params.limit ?? null, params.status ?? null] as const,
  dreamRunStatus: (runId: string) => [...curatedKeys.dream(), 'run-status', runId] as const,
  dreamRunEvidence: (runId: string) => [...curatedKeys.dream(), 'run-evidence', runId] as const,
  profileSignals: (params: { limit?: number }) =>
    [...curatedKeys.all, 'profile-signals', params.limit ?? null] as const,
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

export function useDreamRuns(
  params: DreamRunsParams,
  options?: { enabled?: boolean; refetchInterval?: number | false }
) {
  return useQuery({
    queryKey: curatedKeys.dreamRuns(params),
    queryFn: () =>
      userClient.get<DreamRunListResponse>(
        `${DREAM_RUNS_BASE}${buildQuery({ limit: params.limit, status: params.status })}`
      ),
    enabled: options?.enabled ?? true,
    staleTime: 5_000,
    refetchInterval: options?.refetchInterval,
  })
}

export function useDreamStatus(userId: string | null, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.dreamStatus(userId),
    queryFn: () => userClient.get<DreamStatusResponse>(`${MEMORY_BASE}/dream/status`),
    enabled: (options?.enabled ?? true) && Boolean(userId),
    staleTime: 10_000,
    refetchInterval: 30_000,
  })
}

export function useDreamProfile(userId: string | null, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.dreamProfile(userId),
    queryFn: () => userClient.get<DreamProfileResponse>(`${MEMORY_BASE}/dream/profile`),
    enabled: (options?.enabled ?? true) && Boolean(userId),
    staleTime: 10_000,
  })
}

export function useDreamProfilePatch() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: DreamProfilePatchArgs) =>
      userFetch<DreamProfileResponse>(`${MEMORY_BASE}/dream/profile`, {
        method: 'PATCH',
        body: payload,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.dream() })
    },
  })
}

export function useDreamPreferencesUpdate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: DreamPreferencesUpdateArgs) =>
      userFetch<{
        user_id: string
        mode: string
        mode_options: string[]
        provider: 'xai' | 'gemini'
        provider_model: string
        model: string
      }>(`${MEMORY_BASE}/dream/status`, {
        method: 'PATCH',
        body: payload,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.dream() })
    },
  })
}

export function useActiveDreamRun(userId: string | null) {
  return useQuery({
    queryKey: curatedKeys.dreamRuns({ limit: 1, status: 'active' }),
    queryFn: () =>
      userClient.get<DreamRunListResponse>(
        `${DREAM_RUNS_BASE}${buildQuery({ limit: 1, status: 'active' })}`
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
      userClient.get<DreamRunStatusResponse>(
        `${DREAM_RUNS_BASE}/${encodeURIComponent(runId as string)}`
      ),
    enabled: (options?.enabled ?? true) && Boolean(runId),
    staleTime: 2_000,
    refetchInterval: options?.refetchInterval,
  })
}

export function useDreamRunEvidence(runId: string | null, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: curatedKeys.dreamRunEvidence(runId ?? ''),
    queryFn: () =>
      userClient.get<DreamRunEvidenceResponse>(
        `${DREAM_RUNS_BASE}/${encodeURIComponent(runId as string)}/evidence`
      ),
    enabled: (options?.enabled ?? true) && Boolean(runId),
    staleTime: 5_000,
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
    staleTime: 30_000,
  })
}

// ─── Mutations ───────────────────────────────────────────────────────────────

export interface CreateCuratedArgs {
  payload: CreateCuratedRequest
}

export function useCuratedCreate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ payload }: CreateCuratedArgs) =>
      userClient.post<CreateCuratedResponse>(`${MEMORY_BASE}/curated`, payload),
    onSuccess: () => {
      // The new row may push counts on the users summary, so invalidate
      // both queries unconditionally rather than poking at one entry.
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

export function useDreamRunCreate() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (params: DreamRunCreateArgs) =>
      userClient.post<DreamRunCreateResponse>(
        `${DREAM_RUNS_BASE}${buildQuery({ force: params.force, retry_of_run_id: params.retry_of_run_id })}`
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: curatedKeys.all })
    },
  })
}

export function useDreamRunCancel() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ runId, reason }: DreamRunCancelArgs) =>
      userClient.post<DreamRunCancelResponse>(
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
  const fullUrl = `${getApiBaseUrl()}${url}`
  const done = (async () => {
    const headers = new Headers({ Accept: 'text/event-stream' })
    const accessToken = isLocalAppMode() ? null : await getSupabaseAccessToken()
    if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')

    const response = await fetch(fullUrl, {
      method: 'GET',
      headers,
      credentials: isLocalAppMode() ? 'include' : 'omit',
      signal,
    })
    if (!response.ok) {
      if (response.status === 401) dispatchUserUnauthorized(fullUrl)
      throw new Error(`Dream run event stream failed with ${response.status}`)
    }
    await readDreamEventStream(response, handlers)
  })()

  return {
    abort: () => controller.abort(),
    done,
  }
}
