import { readFileSync } from 'node:fs'
import { FinancialMissionProjectionSchema } from '@/features/missions/contracts'
import {
  projectFinancialMissionProjection,
  useFinancialMission,
} from '@/features/missions/useFinancialMission'
import { ChatWsClient } from '@/shared/api/ws'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { useSyncExternalStore } from 'react'
import { expect, it, vi } from 'vitest'
import { FinancialMissionPlanChip } from '../FinancialMissionPlanChip'
import { ChatTranscriptStore } from '../chatTranscriptStore'

const mocks = vi.hoisted(() => ({ getFinancialMissionBySession: vi.fn() }))
vi.mock('@/features/missions/api', () => mocks)
vi.mock('@/lib/supabaseClient', () => ({ getSupabaseAccessToken: async () => 'replay-only' }))
vi.mock('@/shared/api/runtime', () => ({
  getApiBaseUrl: () => 'http://localhost:8000',
  isLocalAppMode: () => false,
}))

// Opt-in replay of private, real desktop WS frames. The ordinary suite never
// needs the user's ledger or launches a browser/provider.
const capturePath = process.env.VESTRY_MISSION_REPLAY

it.skipIf(!capturePath)(
  'restores and advances the step pill from captured desktop events',
  async () => {
    const capture = JSON.parse(readFileSync(capturePath!, 'utf8'))
    const frames = capture.events
    const sessionId = capture.session_id
    const restoreIndex = frames.findIndex(
      (frame: any) =>
        frame.method === 'vestry/financialMission/updated' &&
        frame.params.mission.mission.version === 3
    )
    expect(restoreIndex).toBeGreaterThan(0)
    const restored = FinancialMissionProjectionSchema.parse(frames[restoreIndex].params.mission)
    mocks.getFinancialMissionBySession.mockResolvedValue(restored)
    const projections = vi.fn(projectFinancialMissionProjection)
    const store = new ChatTranscriptStore({ onFinancialMissionUpdated: projections })
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    function Probe() {
      const { mission, missionRunId } = useFinancialMission(sessionId)
      const state = useSyncExternalStore(store.subscribe, () => store.getSnapshot(sessionId))
      return (
        <>
          <span data-testid="rest-version">{mission?.version}</span>
          <FinancialMissionPlanChip
            mission={state.isProcessing && missionRunId === state.activeRunId ? mission : null}
          />
        </>
      )
    }
    const view = render(
      <QueryClientProvider client={queryClient}>
        <Probe />
      </QueryClientProvider>
    )
    await waitFor(() => expect(screen.getByTestId('rest-version')).toHaveTextContent('3'))

    let socket: ReplaySocket
    class ReplaySocket {
      static OPEN = 1
      static CONNECTING = 0
      static CLOSED = 3
      readyState = 0
      onopen: (() => void) | null = null
      onmessage: ((event: { data: string }) => void) | null = null
      onclose: (() => void) | null = null
      constructor() {
        socket = this
      }
      send() {}
      close() {
        this.readyState = 3
      }
      receive(frame: unknown) {
        this.onmessage?.({ data: JSON.stringify(frame) })
      }
    }
    vi.stubGlobal('WebSocket', ReplaySocket)
    const violation = vi.fn()
    const client = new ChatWsClient({
      onCanonicalNotification: (message, seq) => store.ingestCanonical(sessionId, message, seq),
      onSidecarEnvelope: (envelope) => store.ingestSidecarEnvelope(sessionId, envelope),
      onProtocolViolation: violation,
    })
    try {
      await client.connect(sessionId, 0)
      socket!.readyState = ReplaySocket.OPEN
      socket!.onopen?.()
      await act(async () => {
        for (const frame of frames.slice(0, restoreIndex + 1)) socket!.receive(frame)
      })
      await waitFor(() => expect(screen.getByText('Step 3 / 3')).toBeVisible())
      expect(violation).not.toHaveBeenCalled()
      expect(projections).toHaveBeenLastCalledWith(
        sessionId,
        frames[restoreIndex].params.mission,
        frames[restoreIndex].seq,
        capture.turn_id
      )
      await act(async () => {
        for (const frame of frames.slice(restoreIndex + 1)) socket!.receive(frame)
      })
      await waitFor(() => expect(store.getSnapshot(sessionId).isProcessing).toBe(false))
      await waitFor(() => expect(screen.queryByText('Step 3 / 3')).not.toBeInTheDocument())
      expect(violation).not.toHaveBeenCalled()
    } finally {
      client.close()
      view.unmount()
      queryClient.clear()
      store.reset(sessionId)
      vi.unstubAllGlobals()
    }
  }
)
