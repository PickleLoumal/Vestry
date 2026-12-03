import { type QueryClient, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { getFinancialMissionBySession } from './api'
import { type FinancialMission, FinancialMissionProjectionSchema } from './contracts'

interface OrderedMissionProjection {
  mission: FinancialMission
  globalSeq: number
  runId: string
}

interface FinancialMissionQueryData {
  mission: FinancialMission | null
  missionRunId: string | null
}

// A replay final has already passed the complete sequential selection. Its
// last candidate alone is not necessarily newer than the pre-replay seed.
const replaySelections = new WeakSet<FinancialMissionQueryData>()
const registeredQueryClients = new Map<QueryClient, number>()
const latestProjectionBySession = new Map<string, OrderedMissionProjection>()
const appliedOrderByClient = new WeakMap<QueryClient, Map<string, OrderedMissionProjection>>()

export const financialMissionKeys = {
  all: ['financial-missions'] as const,
  bySession: (sessionId: string) => [...financialMissionKeys.all, 'by-session', sessionId] as const,
}

const compareStrings = (left: string, right: string): number =>
  left === right ? 0 : left > right ? 1 : -1

const fractionalNanoseconds = (value: string): number => {
  const digits = /\.(\d+)(?:Z|[+-]\d{2}:\d{2})$/.exec(value)?.[1] ?? ''
  return Number(digits.padEnd(9, '0').slice(0, 9))
}

function compareTimestamps(left: string, right: string): number {
  const leftMs = Date.parse(left)
  const rightMs = Date.parse(right)
  if (Number.isFinite(leftMs) && Number.isFinite(rightMs)) {
    if (leftMs !== rightMs) return leftMs > rightMs ? 1 : -1
    const fractionOrder = fractionalNanoseconds(left) - fractionalNanoseconds(right)
    if (fractionOrder !== 0) return fractionOrder > 0 ? 1 : -1
    return 0
  }
  return compareStrings(left, right)
}

/** Match the backend by-session winner: version within an id, recency across ids. */
function compareMissionSelection(left: FinancialMission, right: FinancialMission): number {
  if (left.id === right.id) return left.version - right.version
  const updatedAtOrder = compareTimestamps(left.updated_at, right.updated_at)
  return updatedAtOrder === 0 ? compareStrings(left.id, right.id) : updatedAtOrder
}

function compareOrderedProjection(
  left: OrderedMissionProjection,
  right: OrderedMissionProjection
): number {
  const selectionOrder = compareMissionSelection(left.mission, right.mission)
  return selectionOrder === 0 ? left.globalSeq - right.globalSeq : selectionOrder
}

function preferNewerMission(
  current: FinancialMissionQueryData | undefined,
  candidate: FinancialMissionQueryData | undefined
): FinancialMissionQueryData {
  if (candidate && replaySelections.has(candidate)) return candidate
  if (!candidate?.mission) return current ?? { mission: null, missionRunId: null }
  if (!current?.mission) return candidate
  const order = compareMissionSelection(candidate.mission, current.mission)
  // REST has no run identity. A same-version stream/replay event supplies it;
  // dropping that event hides the active step pill after opening a running chat.
  if (order > 0 || (order === 0 && candidate.missionRunId !== null)) return candidate
  return current
}

function applyProjectionToClient(
  queryClient: QueryClient,
  sessionId: string,
  update: OrderedMissionProjection
): boolean {
  const queryKey = financialMissionKeys.bySession(sessionId)
  const current = queryClient.getQueryData<FinancialMissionQueryData>(queryKey)
  const orders = appliedOrderByClient.get(queryClient) ?? new Map()
  const previousOrder = orders.get(sessionId)

  if (current?.mission && compareMissionSelection(update.mission, current.mission) < 0) return false
  if (previousOrder && compareOrderedProjection(update, previousOrder) <= 0) return false

  queryClient.setQueryData<FinancialMissionQueryData>(queryKey, {
    mission: update.mission,
    missionRunId: update.runId,
  })
  orders.set(sessionId, update)
  appliedOrderByClient.set(queryClient, orders)
  return true
}

function projectFinancialMission(
  sessionId: string,
  mission: FinancialMission,
  globalSeq: number,
  runId: string
): boolean {
  if (mission.origin_session_id !== sessionId) return false

  const previous = latestProjectionBySession.get(sessionId)
  const update = { mission, globalSeq, runId }
  if (previous && compareOrderedProjection(update, previous) <= 0) return false
  latestProjectionBySession.set(sessionId, update)
  for (const queryClient of registeredQueryClients.keys()) {
    applyProjectionToClient(queryClient, sessionId, update)
  }
  return true
}

/** Apply a sequenced same-turn Board update without creating a transcript row. */
export function projectFinancialMissionProjection(
  sessionId: string,
  projection: unknown,
  globalSeq: number,
  runId: string
): boolean {
  const parsed = FinancialMissionProjectionSchema.safeParse(projection)
  if (!parsed.success) return false
  return projectFinancialMission(sessionId, parsed.data, globalSeq, runId)
}

/** Prepare historical Board updates without publishing intermediate versions. */
export function createFinancialMissionReplay() {
  const updates: { sessionId: string; projection: unknown; globalSeq: number; runId: string }[] = []
  return {
    add(sessionId: string, projection: unknown, globalSeq: number, runId: string) {
      updates.push({ sessionId, projection, globalSeq, runId })
    },
    async prepare(isCurrent: () => boolean = () => true, reportProgress?: () => void): Promise<() => boolean> {
      const clients = [...registeredQueryClients.keys()]
      const sessions = [...new Set(updates.map(({ sessionId }) => sessionId))]
      const seeds = new Map(sessions.map((id) => [id, latestProjectionBySession.get(id)]))
      const latest = new Map(seeds)
      const clientStates = clients.map((client) => ({
        client,
        sessions: new Map(
          sessions.map((id) => {
            const data = client.getQueryData<FinancialMissionQueryData>(
              financialMissionKeys.bySession(id)
            )
            const order = appliedOrderByClient.get(client)?.get(id)
            return [id, { data, order, selectedData: data, selectedOrder: order }]
          })
        ),
      }))
      let count = 0
      let deadline = performance.now() + 8
      for (const { sessionId, projection, globalSeq, runId } of updates) {
        // Retain only selected parsed graphs. Keeping every parsed graph until
        // commit would duplicate the entire raw history in memory.
        const parsed = FinancialMissionProjectionSchema.safeParse(projection)
        const update =
          parsed.success && parsed.data.origin_session_id === sessionId
            ? { mission: parsed.data, globalSeq, runId }
            : null
        const previous = latest.get(sessionId)
        if (update && (!previous || compareOrderedProjection(update, previous) > 0)) {
          latest.set(sessionId, update)
          for (const state of clientStates) {
            const target = state.sessions.get(sessionId)!
            if (
              target.selectedData?.mission &&
              compareMissionSelection(update.mission, target.selectedData.mission) < 0
            )
              continue
            if (target.selectedOrder && compareOrderedProjection(update, target.selectedOrder) <= 0)
              continue
            target.selectedData = { mission: update.mission, missionRunId: update.runId }
            target.selectedOrder = update
          }
        }
        if (++count >= 200 || performance.now() >= deadline) {
          await new Promise<void>((resolve) => setTimeout(resolve, 0))
          if (!isCurrent()) return () => false
          reportProgress?.()
          count = 0
          deadline = performance.now() + 8
        }
      }
      return () => {
        // REST, another projection or a newly mounted consumer may have changed
        // the seeds while we yielded. Refold before publishing in that case.
        if (
          registeredQueryClients.size !== clients.length ||
          clients.some((client) => !registeredQueryClients.has(client))
        )
          return false
        if (sessions.some((id) => latestProjectionBySession.get(id) !== seeds.get(id))) return false
        for (const state of clientStates) {
          for (const [id, target] of state.sessions) {
            if (
              state.client.getQueryData(financialMissionKeys.bySession(id)) !== target.data ||
              appliedOrderByClient.get(state.client)?.get(id) !== target.order
            )
              return false
          }
        }
        for (const [id, update] of latest) {
          if (update) latestProjectionBySession.set(id, update)
        }
        for (const state of clientStates) {
          for (const [id, target] of state.sessions) {
            if (target.selectedOrder === target.order) continue
            replaySelections.add(target.selectedData!)
            try {
              state.client.setQueryData(financialMissionKeys.bySession(id), target.selectedData)
            } finally {
              replaySelections.delete(target.selectedData!)
            }
            const orders = appliedOrderByClient.get(state.client) ?? new Map()
            orders.set(id, target.selectedOrder!)
            appliedOrderByClient.set(state.client, orders)
          }
        }
        return true
      }
    },
  }
}

export function useFinancialMission(sessionId: string | null) {
  const queryClient = useQueryClient()

  useEffect(() => {
    registeredQueryClients.set(queryClient, (registeredQueryClients.get(queryClient) ?? 0) + 1)
    if (sessionId) {
      const projected = latestProjectionBySession.get(sessionId)
      if (projected) applyProjectionToClient(queryClient, sessionId, projected)
    }
    return () => {
      const remaining = (registeredQueryClients.get(queryClient) ?? 1) - 1
      if (remaining > 0) registeredQueryClients.set(queryClient, remaining)
      else registeredQueryClients.delete(queryClient)
    }
  }, [queryClient, sessionId])

  const missionQuery = useQuery({
    queryKey: financialMissionKeys.bySession(sessionId ?? ''),
    queryFn: async ({ signal }) => {
      const mission = await getFinancialMissionBySession(sessionId ?? '', signal)
      const projected = latestProjectionBySession.get(sessionId ?? '')
      return preferNewerMission(
        projected
          ? { mission: projected.mission, missionRunId: projected.runId }
          : undefined,
        { mission, missionRunId: null }
      )
    },
    enabled: Boolean(sessionId),
    retry: false,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    // Query Core exposes this callback as unknown; this key has one data contract.
    structuralSharing: (current, candidate) => preferNewerMission(
      current as FinancialMissionQueryData | undefined,
      candidate as FinancialMissionQueryData,
    ),
  })

  const mission = missionQuery.data?.mission ?? null

  return {
    mission,
    missionRunId: missionQuery.data?.missionRunId ?? null,
    isLoading: missionQuery.isLoading,
    isRefreshing: missionQuery.isFetching,
    error: missionQuery.error ?? null,
  }
}
