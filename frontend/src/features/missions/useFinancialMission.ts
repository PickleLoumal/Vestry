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
    structuralSharing: (current, candidate) => preferNewerMission(current, candidate),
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
