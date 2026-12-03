import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { FinancialMission } from './contracts'
import {
  createFinancialMissionReplay,
  financialMissionKeys,
  projectFinancialMissionProjection,
  useFinancialMission,
} from './useFinancialMission'

const apiMocks = vi.hoisted(() => ({
  getFinancialMissionBySession: vi.fn(),
}))

vi.mock('./api', () => apiMocks)

function missionFixture(version: number): FinancialMission {
  return {
    id: 'mission-1',
    user_id: 'user-1',
    ledger_id: 'ledger-1',
    origin_session_id: 'session-1',
    objective: 'Decide whether to repay the mortgage early',
    status: 'active',
    version,
    acceptance_clauses: [
      {
        clause_id: 'liquidity',
        type: 'required_metric',
        metric_key: 'post_repayment_liquidity',
        scenario_id: 'repay_now',
      },
    ],
    outcome_evaluation_plan: {
      schema_version: 1,
      method: 'all_clauses',
      clause_ids: ['liquidity'],
    },
    active_ledger_revision: 1,
    token_budget: 20_000,
    tokens_used: version === 1 ? 1_000 : 2_000,
    deadline_at: null,
    created_at: '2026-08-27T00:00:00Z',
    updated_at: '2026-08-27T00:00:01Z',
    completed_at: null,
    nodes: [],
    edges: [],
    resources: [],
  }
}

function missionProjection(mission: FinancialMission) {
  const { nodes, edges, resources, ...record } = mission
  return { mission: record, nodes, edges, resources }
}

describe('useFinancialMission', () => {
  it('restores same-version stream ownership after REST wins the initial fetch', async () => {
    const sessionId = 'session-rest-before-replay'
    const mission = { ...missionFixture(3), origin_session_id: sessionId }
    apiMocks.getFinancialMissionBySession.mockResolvedValue(mission)
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useFinancialMission(sessionId), { wrapper })
    await waitFor(() => expect(result.current.mission?.version).toBe(3))
    expect(result.current.missionRunId).toBeNull()
    act(() => {
      projectFinancialMissionProjection(sessionId, missionProjection(mission), 30, 'run-current')
    })
    await waitFor(() => expect(result.current.missionRunId).toBe('run-current'))
    act(() => {
      queryClient.setQueryData(financialMissionKeys.bySession(sessionId), {
        mission,
        missionRunId: null,
      })
    })
    expect(result.current.missionRunId).toBe('run-current')
  })

  it('exposes the run that produced the visible Mission projection', async () => {
    const sessionId = 'session-run-ownership'
    apiMocks.getFinancialMissionBySession.mockResolvedValue(null)
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useFinancialMission(sessionId), { wrapper })
    await waitFor(() => expect(result.current.isLoading).toBe(false))

    act(() => {
      projectFinancialMissionProjection(
        sessionId,
        missionProjection({ ...missionFixture(1), origin_session_id: sessionId }),
        1,
        'run-current'
      )
    })

    await waitFor(() => expect(result.current.mission?.id).toBe('mission-1'))
    expect(result.current.missionRunId).toBe('run-current')
  })

  it('restores once from REST and then advances from the original Chat stream', async () => {
    apiMocks.getFinancialMissionBySession.mockResolvedValue(missionFixture(1))

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )

    const { result } = renderHook(() => useFinancialMission('session-1'), { wrapper })

    await waitFor(() => expect(result.current.mission?.version).toBe(1))
    act(() => {
      projectFinancialMissionProjection(
        'session-1',
        missionProjection(missionFixture(2)),
        2,
        'run-1'
      )
    })
    await waitFor(() => expect(result.current.mission?.version).toBe(2))

    const terminal = { ...missionFixture(3), status: 'completed' as const }
    const { nodes, edges, resources, ...record } = terminal
    act(() => {
      projectFinancialMissionProjection(
        'session-1',
        { mission: record, nodes, edges, resources },
        3,
        'run-1'
      )
    })
    await waitFor(() =>
      expect(result.current.mission).toMatchObject({ version: 3, status: 'completed' })
    )
    expect(apiMocks.getFinancialMissionBySession).toHaveBeenCalledTimes(1)
  })

  it('projects accepted Mission Board updates monotonically and rejects another Chat origin', async () => {
    const sessionId = 'session-projection'
    apiMocks.getFinancialMissionBySession.mockResolvedValue(null)
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useFinancialMission(sessionId), { wrapper })
    await waitFor(() => expect(result.current.isLoading).toBe(false))

    const current = {
      ...missionFixture(3),
      origin_session_id: sessionId,
      objective: 'Current mission projection',
    }
    act(() => {
      projectFinancialMissionProjection(sessionId, missionProjection(current), 30, 'run-current')
    })
    await waitFor(() =>
      expect(result.current.mission?.objective).toBe('Current mission projection')
    )

    act(() => {
      projectFinancialMissionProjection(
        sessionId,
        missionProjection({
          ...missionFixture(2),
          origin_session_id: sessionId,
          objective: 'Stale mission projection',
        }),
        31,
        'run-current'
      )
      projectFinancialMissionProjection(
        sessionId,
        missionProjection({
          ...missionFixture(3),
          origin_session_id: sessionId,
          objective: 'Out-of-order mission projection',
        }),
        29,
        'run-current'
      )
      projectFinancialMissionProjection(
        sessionId,
        missionProjection({
          ...missionFixture(4),
          origin_session_id: 'another-session',
          objective: 'Wrong Chat projection',
        }),
        32,
        'run-current'
      )
    })
    expect(result.current.mission).toMatchObject({
      version: 3,
      objective: 'Current mission projection',
      origin_session_id: sessionId,
    })

    act(() => {
      projectFinancialMissionProjection(
        sessionId,
        missionProjection({
          ...missionFixture(4),
          origin_session_id: sessionId,
          objective: 'Query-repaired mission projection',
        }),
        33,
        'run-current'
      )
    })

    await waitFor(() =>
      expect(result.current.mission).toMatchObject({
        version: 4,
        objective: 'Query-repaired mission projection',
        origin_session_id: sessionId,
      })
    )

    const replacement = {
      ...missionFixture(1),
      id: 'mission-2',
      origin_session_id: sessionId,
      objective: 'Newer replacement Mission',
      updated_at: '2026-08-27T00:00:02Z',
    }
    act(() => {
      projectFinancialMissionProjection(
        sessionId,
        missionProjection(replacement),
        34,
        'run-replacement'
      )
      projectFinancialMissionProjection(
        sessionId,
        missionProjection({
          ...missionFixture(99),
          id: 'mission-older',
          origin_session_id: sessionId,
          objective: 'Older different-id Mission',
          updated_at: '2026-08-27T00:00:00Z',
        }),
        35,
        'run-replacement'
      )
    })
    await waitFor(() => expect(result.current.mission?.id).toBe('mission-2'))

    act(() => {
      queryClient.setQueryData(financialMissionKeys.bySession(sessionId), {
        mission: {
          ...missionFixture(99),
          objective: 'Late stale REST projection',
        },
        missionRunId: null,
      })
    })
    expect(result.current.mission).toMatchObject({
      id: 'mission-2',
      version: 1,
      objective: 'Newer replacement Mission',
    })
  })
})

describe('private Mission history preparation', () => {
  it('preserves sequential selection with cached versions and publishes only the final board', async () => {
    const sessionId = 'private-history-sequential'
    const seed = {
      ...missionFixture(9),
      origin_session_id: sessionId,
      updated_at: '2026-08-27T00:00:30Z',
    }
    apiMocks.getFinancialMissionBySession.mockResolvedValue(seed)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useFinancialMission(sessionId), { wrapper })
    await waitFor(() => expect(result.current.isLoading).toBe(false))
    act(() => {
      projectFinancialMissionProjection(sessionId, missionProjection(seed), 1, 'seed')
    })
    const before = client.getQueryData(financialMissionKeys.bySession(sessionId))
    const writes = vi.spyOn(client, 'setQueryData')
    const batch = createFinancialMissionReplay()
    batch.add(
      sessionId,
      missionProjection({ ...seed, version: 10, updated_at: '2026-08-27T00:00:10Z' }),
      2,
      'same-id'
    )
    batch.add(
      sessionId,
      missionProjection({
        ...seed,
        id: 'mission-2',
        version: 1,
        updated_at: '2026-08-27T00:00:20Z',
      }),
      3,
      'replacement'
    )
    batch.add(sessionId, { invalid: true }, 4, 'invalid')
    batch.add('wrong-session', missionProjection(seed), 5, 'wrong')
    const commit = await batch.prepare()
    expect(client.getQueryData(financialMissionKeys.bySession(sessionId))).toBe(before)
    expect(writes).not.toHaveBeenCalled()
    act(() => {
      expect(commit()).toBe(true)
    })
    expect(writes).toHaveBeenCalledTimes(1)
    expect(client.getQueryData(financialMissionKeys.bySession(sessionId))).toMatchObject({
      mission: { id: 'mission-2', version: 1 },
      missionRunId: 'replacement',
    })
    writes.mockRestore()
  })

  it('refolds when REST changes a seed and cancellation publishes nothing', async () => {
    const sessionId = 'private-history-rest-race'
    const seed = { ...missionFixture(1), origin_session_id: sessionId }
    apiMocks.getFinancialMissionBySession.mockResolvedValue(seed)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useFinancialMission(sessionId), { wrapper })
    await waitFor(() => expect(result.current.isLoading).toBe(false))
    const batch = createFinancialMissionReplay()
    for (let i = 2; i < 220; i++)
      batch.add(sessionId, missionProjection({ ...seed, version: i }), i, 'history')
    const reportProgress = vi.fn()
    const commit = await batch.prepare(undefined, reportProgress)
    expect(reportProgress).toHaveBeenCalled()
    const rest = { mission: { ...seed, version: 500 }, missionRunId: null }
    act(() => {
      client.setQueryData(financialMissionKeys.bySession(sessionId), rest)
    })
    const afterRest = client.getQueryData(financialMissionKeys.bySession(sessionId))
    expect(commit()).toBe(false)
    const commitAgain = await batch.prepare()
    expect(client.getQueryData(financialMissionKeys.bySession(sessionId))).toBe(afterRest)
    act(() => {
      expect(commitAgain()).toBe(true)
    })
    expect(client.getQueryData(financialMissionKeys.bySession(sessionId))).toBe(afterRest)
    const abandoned = createFinancialMissionReplay()
    abandoned.add(sessionId, missionProjection({ ...seed, version: 999 }), 999, 'abandoned')
    await abandoned.prepare()
    expect(client.getQueryData(financialMissionKeys.bySession(sessionId))).toBe(afterRest)
  })
})
