/**
 * Resident chat stream provider (VES-168 · F1 + event-sourcing b-provider-store).
 *
 * Mounted above the router so the chat WebSocket and the transcript store both
 * survive route changes ("the agent process owns the session; the UI is just a
 * subscriber"). It owns one {@link ChatWsClient} per resident session plus a
 * single {@link ChatTranscriptStore}, and performs **resident ingest**: WS
 * envelopes are projected into the store regardless of whether the chat view
 * is mounted, so navigating away or switching sessions mid-turn no longer
 * drops thinking steps or freezes the run.
 *
 * Cold session → bounded canonical history tail (`after_seq=0`). Warm sessions resume
 * from their durable cursor. Owner changes and reconnects cross the same replay
 * barrier before any forwarded mutation or queued follow-up can use transport.
 */

import { onlineManager, useQueryClient } from '@tanstack/react-query'
import { MaterializedToolEvidenceSchema } from '@vestry/runtime-contracts'
import { resolveRunEvidenceAgentsSessionsSessionIdRunsRunIdEvidencePost } from '@/shared/api/generated/endpoints/agents/agents'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  invalidateChatSessionList,
  isChatSessionAttentionEvent,
  isChatTerminalAttentionStatus,
} from '@/features/chat/sessionListLifecycle'
import {
  createFinancialMissionReplay,
  projectFinancialMissionProjection,
} from '@/features/missions/useFinancialMission'
import { captureTelemetryError, captureTelemetryEvent } from '@/lib/telemetry'
import {
  type ChatTranscriptReplica,
  CHAT_TRANSCRIPT_PROJECTION_VERSION,
  ChatTranscriptStore,
} from '@/pages/ChatPage/chatTranscriptStore'
import { chatMentionPath } from '@/pages/ChatPage/mentions/types'
import { discardChatAttachments } from '@/shared/api/chatAttachments'
import { safeParseRuntimeStreamEvent } from '@/shared/api/streaming'
import {
  type ChatClientRequest,
  type ChatHistoryPage,
  type ChatItemDeltaMessage,
  parseChatSessionState,
  type ChatTurnWire,
  ChatWsClient,
  type ChatWsHandlers,
  ChatWsRequestError,
  type ChatWsStatus,
} from '@/shared/api/ws'
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  type ChatQueueingPreference,
  type ChatTurnSubmission,
  QueuedFollowUpsStore,
} from './chatTurnQueue'
import { ChatWindowCoordinator } from './chatWindowCoordinator'
import { ChatStreamContext } from './chatStreamContext'

export { useChatStream, useOptionalChatStream } from './chatStreamContext'

type ChatOwnerIntent =
  | { kind: 'submit'; payload: ChatTurnSubmission }
  | { kind: 'history-page'; payload: { beforeSequence: number } }
  | { kind: 'revert'; payload: { beforeTurnId: string } }
  | { kind: 'fork'; payload: { attachmentSourceIds: string[] } }
  | { kind: 'interrupt'; payload: Record<string, never> }
  | { kind: 'steer-queued'; payload: { clientUserMessageId: string } }
  | { kind: 'retry-queued'; payload: { clientUserMessageId: string } }
  | { kind: 'resume-queue'; payload: Record<string, never> }
  | { kind: 'reorder-queue'; payload: { orderedIds: readonly string[] } }
  | { kind: 'restore-queued'; payload: { index: number; submission: ChatTurnSubmission } }
  | { kind: 'remove-queued'; payload: { clientUserMessageId: string } }
  | { kind: 'delete-queued'; payload: { clientUserMessageId: string } }
  | { kind: 'set-queueing-preference'; payload: { preference: ChatQueueingPreference } }
  | {
      kind: 'tool-permission'
      payload: Extract<ChatClientRequest, { method: 'vestry/toolPermission/resolve' }>['params']
    }

type ChatThreadFrame =
  | {
      kind: 'canonical'
      message: Parameters<ChatTranscriptStore['ingestCanonical']>[1]
      globalSeq: number
    }
  | { kind: 'transient'; notification: ChatItemDeltaMessage }
  | { kind: 'sidecar'; envelope: Parameters<ChatTranscriptStore['ingestSidecarEnvelope']>[1] }
  | { kind: 'replica'; replica: ChatTranscriptReplica }
  | { kind: 'local-start'; submission: ChatTurnSubmission }
  | { kind: 'local-steer'; submission: ChatTurnSubmission; turnId: string }
  | { kind: 'local-steer-rejected'; clientUserMessageId: string }
  | { kind: 'local-missing-active-turn'; turnId: string }
  | { kind: 'protocol-failure'; runId: string | null; message: string; globalSeq: number }

const mismatchedSteerTurnId = (error: unknown): string | null => {
  if (!(error instanceof ChatWsRequestError) || error.code !== 'EXPECTED_TURN_MISMATCH') return null
  const actualTurnId = error.data?.actualTurnId
  return typeof actualTurnId === 'string' && actualTurnId ? actualTurnId : null
}

type ChatSteerRoute = Extract<
  Awaited<ReturnType<QueuedFollowUpsStore['routeForTransport']>>,
  { kind: 'steer' }
>

function localInput(submission: ChatTurnSubmission) {
  const { clientUserMessageId, query, mentions, images, files } = submission
  return { requestId: clientUserMessageId, query, mentions, images, files }
}

const monotonicNow = (): number =>
  typeof performance === 'undefined' ? Date.now() : performance.now()

const afterNextBrowserPaint = (callback: () => void): void => {
  if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
    setTimeout(callback, 0)
    return
  }
  // React's external-store update commits before the first callback. The
  // browser paints that commit between the two animation frames.
  window.requestAnimationFrame(() => window.requestAnimationFrame(callback))
}

type TurnCompletedMessage = Parameters<NonNullable<ChatWsHandlers['onTurnCompleted']>>[0]

function reportTurnCompletedTelemetry(
  sessionId: string,
  message: TurnCompletedMessage,
  store: ChatTranscriptStore,
  reportedKeys: Set<string>
): void {
  if (!store.getSnapshot(sessionId).historyReady) return
  const key = `${message.turn.id}:${message.turn.status}`
  if (reportedKeys.has(key)) return
  reportedKeys.add(key)
  if (message.turn.status === 'inProgress') return
  const eventName =
    message.turn.status === 'completed'
      ? 'chat_run_completed'
      : message.turn.status === 'interrupted'
        ? 'chat_run_interrupted'
        : 'chat_run_failed'
  captureTelemetryEvent(eventName, {
    result: message.turn.status,
    session_id: sessionId,
    run_id: message.turn.id,
  })
}

function clearTurnTiming(
  turnId: string,
  runClientTurnIds: Map<string, string>,
  clientTurnTimings: Map<string, { sessionId: string; startedAt: number }>
): void {
  const clientTurnId = runClientTurnIds.get(turnId)
  if (clientTurnId) clientTurnTimings.delete(clientTurnId)
  runClientTurnIds.delete(turnId)
}

function handleTerminalAttention(
  sessionId: string,
  status: TurnCompletedMessage['turn']['status'],
  replayingSessionIds: ReadonlySet<string>,
  replayAttentionSessionIds: Set<string>
): void {
  if (!isChatTerminalAttentionStatus(status)) return
  if (replayingSessionIds.has(sessionId)) {
    replayAttentionSessionIds.add(sessionId)
    return
  }
  invalidateChatSessionList()
}

// Transport loss or an internal RPC error can follow a committed mutation.
function mutationOutcomeUnknown(error: unknown): boolean {
  const code = error && typeof error === 'object' && 'code' in error ? error.code : undefined
  return typeof code !== 'string' || code.startsWith('TRANSPORT_') ||
    code === 'INTERNAL_ERROR' || code === '-32603' || code === 'REQUEST_FAILED'
}

function handleStartRequestFailure(
  sessionId: string,
  submission: ChatTurnSubmission,
  error: unknown,
  queue: QueuedFollowUpsStore,
  store: ChatTranscriptStore
): boolean {
  const rejected = queue.rejectStart(sessionId, submission.clientUserMessageId)
  if (mutationOutcomeUnknown(error)) return true
  if (rejected) {
    store.rejectLocalTurn(
      sessionId,
      error instanceof Error ? error.message : 'Failed to start the turn'
    )
  }
  return false
}

export interface ChatStreamContextValue {
  status: ChatWsStatus
  /** The resident transcript store (subscribe via `useSyncExternalStore`). */
  store: ChatTranscriptStore
  /** The single observable input-queue state shared by transport and composer UI. */
  turnQueue: QueuedFollowUpsStore
  /**
   * Bind the resident socket to a session. Cold sessions load a bounded history tail
   * + rebuild; warm (cached) sessions resume the incremental tail.
   */
  connect: (sessionId: string) => void
  loadOlderHistory: (sessionId: string) => Promise<void>
  submitTurn: (
    sessionId: string,
    submission: ChatTurnSubmission
  ) => Promise<'start' | 'steer' | 'queued' | 'failed'>
  forkThread: (sessionId: string, attachmentSourceIds?: string[]) => Promise<string>
  revertThread: (sessionId: string, beforeTurnId: string) => Promise<void>
  interruptTurn: (sessionId: string) => Promise<void>
  steerQueuedTurn: (sessionId: string, clientUserMessageId: string) => Promise<boolean>
  retryQueuedTurn: (sessionId: string, clientUserMessageId: string) => Promise<boolean>
  resumeQueuedTurns: (sessionId: string) => Promise<void>
  reorderQueuedTurns: (sessionId: string, orderedIds: readonly string[]) => Promise<void>
  restoreQueuedTurn: (
    sessionId: string,
    index: number,
    submission: ChatTurnSubmission
  ) => Promise<void>
  removeQueuedTurn: (
    sessionId: string,
    clientUserMessageId: string
  ) => Promise<{ index: number; submission: ChatTurnSubmission } | null>
  deleteQueuedTurn: (sessionId: string, clientUserMessageId: string) => Promise<void>
  setQueueingPreference: (sessionId: string, preference: ChatQueueingPreference) => Promise<void>
  sendToolPermission: (
    params: Extract<ChatClientRequest, { method: 'vestry/toolPermission/resolve' }>['params']
  ) => Promise<void>
}

export function ChatStreamProvider({ children }: { children: ReactNode }) {
  const { me } = useUserAuth()
  const actorId = me?.id ?? null
  return <ActorChatStreamProvider key={actorId ?? 'anonymous'} actorId={actorId}>{children}</ActorChatStreamProvider>
}

// React owns the authenticated chat lifetime: changing actor replaces all refs,
// stores and callbacks, and the existing unmount cleanup releases transports.
function ActorChatStreamProvider({ children, actorId }: { children: ReactNode; actorId: string | null }) {
  const { me } = useUserAuth()
  const queryClient = useQueryClient()
  const clientsRef = useRef<Map<string, ChatWsClient>>(new Map())
  const windowCoordinatorRef = useRef(new ChatWindowCoordinator())
  const turnQueueRef = useRef(new QueuedFollowUpsStore())
  const initialQueueReadyRef = useRef<{
    promise: Promise<void>
    resolve: () => void
    reject: (error: unknown) => void
  } | null>(null)
  if (!initialQueueReadyRef.current) {
    let resolve: () => void = () => undefined
    let reject: (error: unknown) => void = () => undefined
    const promise = new Promise<void>((done, fail) => {
      resolve = done
      reject = fail
    })
    initialQueueReadyRef.current = { promise, resolve, reject }
  }
  const queueReadyRef = useRef<Promise<void>>(initialQueueReadyRef.current.promise)
  const ownerIntentHandlerRef = useRef<
    (sessionId: string, intent: ChatOwnerIntent) => Promise<unknown>
  >(async () => {
    throw new Error('Chat owner intent handler is not ready.')
  })
  const startClaimedSubmissionRef = useRef<
    (sessionId: string, submission: ChatTurnSubmission) => Promise<boolean>
  >(async () => false)
  const sendSteerRef = useRef<
    (
      sessionId: string,
      route: Extract<
        Awaited<ReturnType<QueuedFollowUpsStore['routeForTransport']>>,
        { kind: 'steer' }
      >
    ) => Promise<boolean>
  >(async () => false)
  const refreshSnapshotRef = useRef<(sessionId: string) => Promise<ChatTranscriptReplica>>(async () => { throw new Error('Transcript recovery is not ready') })
  const refreshingSnapshotsRef = useRef(new Map<string, Promise<ChatTranscriptReplica>>())
  const recoverTranscriptRef = useRef<(sessionId: string) => Promise<void>>(async () => undefined)
  const recoveringTranscriptsRef = useRef(new Map<string, Promise<void>>())
  const replacedStoreRef = useRef<ChatTranscriptStore | null>(null)
  const connectOwnerRef = useRef<(sessionId: string) => void>(() => undefined)
  const localReverts = useRef(new Map<string, { beforeTurnId: string; done: Promise<void> }>())
  const activeClientRef = useRef<ChatWsClient | null>(null)
  const storeRef = useRef<ChatTranscriptStore | null>(null)
  const currentSessionIdRef = useRef<string | null>(null)
  const replayingSessionIdsRef = useRef<Set<string>>(new Set())
  const replayAttentionSessionIdsRef = useRef<Set<string>>(new Set())
  const clientTurnTimingsRef = useRef<Map<string, { sessionId: string; startedAt: number }>>(
    new Map()
  )
  const runClientTurnIdsRef = useRef<Map<string, string>>(new Map())
  const reportedTelemetryKeysRef = useRef<Set<string>>(new Set())
  const disposedRef = useRef(false)
  const ownerReplayGatesRef = useRef<Map<string, { promise: Promise<void>; resolve: () => void }>>(
    new Map()
  )
  const [status, setStatus] = useState<ChatWsStatus>('idle')

  const completeOwnerReplay = useCallback((sessionId: string): void => {
    const gate = ownerReplayGatesRef.current.get(sessionId)
    if (!gate) return
    ownerReplayGatesRef.current.delete(sessionId)
    gate.resolve()
  }, [])

  if (storeRef.current === null ||
    !(storeRef.current instanceof ChatTranscriptStore) ||
    storeRef.current.projectionVersion !== CHAT_TRANSCRIPT_PROJECTION_VERSION) {
    replacedStoreRef.current = storeRef.current
    storeRef.current = new ChatTranscriptStore({
      resolveEvidence: (sessionId, runId, version, references) =>
        queryClient.fetchQuery({
          queryKey: ['chat-evidence', actorId, sessionId, runId, version, references],
          staleTime: Infinity,
          queryFn: async () => {
            const result = await resolveRunEvidenceAgentsSessionsSessionIdRunsRunIdEvidencePost(
              sessionId,
              runId,
              { frontier_version: version, references }
            )
            return Object.fromEntries(
              Object.entries(result.evidence).map(([ref, value]) => [
                ref,
                MaterializedToolEvidenceSchema.parse(value),
              ])
            )
          },
        }),
      createReplayEffects: () => {
        const missions = createFinancialMissionReplay()
        let changedScope: 'ledger' | 'all' | undefined
        return {
          onDataChanged: (scope) => {
            if (changedScope !== 'all') changedScope = scope ?? 'ledger'
          },
          onFinancialMissionUpdated: (...args) => missions.add(...args),
          prepare: async (isCurrent, reportProgress) => {
            const commit = await missions.prepare(isCurrent, reportProgress)
            return () => {
              if (!commit()) return false
              if (changedScope === 'all') void queryClient.invalidateQueries()
              else if (changedScope) void invalidateLedgerDerivedQueries(queryClient)
              return true
            }
          },
        }
      },
      onDataChanged: (scope) => {
        if (scope === 'all') void queryClient.invalidateQueries()
        else void invalidateLedgerDerivedQueries(queryClient)
      },
      onFinancialMissionUpdated: (sessionId, projection, globalSeq, runId) => {
        projectFinancialMissionProjection(sessionId, projection, globalSeq, runId)
      },
      // LRU eviction closes the matching transport and forgets its cursor so a
      // later revisit rebuilds from a full replay.
      onEvict: (sessionId) => {
        completeOwnerReplay(sessionId)
        const client = clientsRef.current.get(sessionId)
        client?.resetSessionSeq(sessionId)
        client?.close()
        clientsRef.current.delete(sessionId)
        replayingSessionIdsRef.current.delete(sessionId)
        replayAttentionSessionIdsRef.current.delete(sessionId)
        turnQueueRef.current.deleteIdle(sessionId)
        void windowCoordinatorRef.current.releaseThread(sessionId)
      },
    })
    const previous = replacedStoreRef.current
    if (previous?.projectionVersion === CHAT_TRANSCRIPT_PROJECTION_VERSION) {
      const sessionIds = new Set(clientsRef.current.keys())
      if (currentSessionIdRef.current) sessionIds.add(currentSessionIdRef.current)
      for (const sessionId of sessionIds)
        storeRef.current.importReplica(sessionId, previous.exportReplica(sessionId))
    }
  }

  const store = storeRef.current
  useEffect(
    () => onlineManager.subscribe((online) => {
      if (online) store.resumeEvidenceReads()
    }),
    [store]
  )

  const requireOwnerReplay = useCallback((sessionId: string): void => {
    if (ownerReplayGatesRef.current.has(sessionId)) return
    let resolve: () => void = () => undefined
    const promise = new Promise<void>((done) => {
      resolve = done
    })
    ownerReplayGatesRef.current.set(sessionId, { promise, resolve })
  }, [])

  const waitForOwnerReplay = useCallback(async (sessionId: string): Promise<void> => {
    await ownerReplayGatesRef.current.get(sessionId)?.promise
    const error = storeRef.current?.getSnapshot(sessionId).historyError
    if (error) throw new ChatWsRequestError('CHAT_BOOTSTRAP_FAILED', error)
  }, [])

  useEffect(() => {
    windowCoordinatorRef.current.setIntentHandler((sessionId, intent) =>
      ownerIntentHandlerRef.current(sessionId, intent as ChatOwnerIntent)
    )
    windowCoordinatorRef.current.setSnapshotProvider((sessionId, forceReplay) =>
      forceReplay ? refreshSnapshotRef.current(sessionId) : store.exportReplica(sessionId)
    )
  }, [store])
  const importOrRecoverReplica = useCallback(async (sessionId: string, replica: ChatTranscriptReplica) => {
    if (store.importReplica(sessionId, replica)) return
    await recoverTranscriptRef.current(sessionId)
  }, [store])
  recoverTranscriptRef.current = (sessionId) => {
    const pending = recoveringTranscriptsRef.current.get(sessionId)
    if (pending) return pending
    // Every window asks the elected owner. Only that owner's existing socket
    // resets its cursor; a follower never opens a parallel recovery transport.
    const recovery = (async () => {
      try {
        const refreshed = await windowCoordinatorRef.current.requestThreadSnapshot<ChatTranscriptReplica>(sessionId, { forceReplay: true })
        if (disposedRef.current || storeRef.current !== store) return
        if (!store.importReplica(sessionId, refreshed)) throw new Error('Incompatible transcript replica')
      } catch {
        if (!disposedRef.current && storeRef.current === store)
          store.failReplay(sessionId, 'Unable to load this conversation. Please try again.', true)
      }
    })().finally(() => {
      if (recoveringTranscriptsRef.current.get(sessionId) === recovery)
        recoveringTranscriptsRef.current.delete(sessionId)
    })
    recoveringTranscriptsRef.current.set(sessionId, recovery)
    return recovery
  }

  useEffect(() => {
    for (const gate of ownerReplayGatesRef.current.values()) gate.resolve()
    ownerReplayGatesRef.current.clear()
    const binding = Promise.all([
      turnQueueRef.current.bindActor(actorId),
      windowCoordinatorRef.current.bindActor(actorId),
    ]).then(() => undefined)
    queueReadyRef.current = binding
    const initialGate = initialQueueReadyRef.current
    if (initialGate) binding.then(initialGate.resolve, initialGate.reject)
  }, [actorId])

  useEffect(
    () =>
      windowCoordinatorRef.current.subscribeFrames((sessionId, rawFrame) => {
        const frame = rawFrame as ChatThreadFrame
        if (frame.kind === 'canonical') {
          store.ingestCanonical(sessionId, frame.message, frame.globalSeq)
        } else if (frame.kind === 'transient') {
          store.ingestTransientCanonical(sessionId, frame.notification)
        } else if (frame.kind === 'sidecar') {
          // BroadcastChannel structured clones are another external boundary.
          // WS events are validated by ChatWsClient before its callback below.
          const envelope = frame.envelope
          if (!envelope || !Number.isSafeInteger(envelope.globalSeq) || envelope.globalSeq < 0) return
          const parsed = safeParseRuntimeStreamEvent(envelope.event)
          if (!parsed.success) {
            store.reportProtocolViolation(sessionId,
              typeof envelope.event?.run_id === 'string' ? envelope.event.run_id : null,
              'Invalid runtime event contract', envelope.globalSeq)
            return
          }
          store.ingestSidecarEnvelope(sessionId, { ...envelope, event: parsed.data })
        } else if (frame.kind === 'replica') {
          void importOrRecoverReplica(sessionId, frame.replica)
        } else if (frame.kind === 'local-start') {
          store.startLocalTurn(sessionId, localInput(frame.submission))
        } else if (frame.kind === 'local-steer') {
          store.stageLocalSteer(sessionId, localInput(frame.submission), frame.turnId)
        } else if (frame.kind === 'local-steer-rejected') {
          store.rejectLocalSteer(sessionId, frame.clientUserMessageId)
        } else if (frame.kind === 'local-missing-active-turn') {
          store.reconcileMissingActiveTurn(sessionId, frame.turnId)
        } else if (frame.kind === 'protocol-failure') {
          store.reportProtocolViolation(sessionId, frame.runId, frame.message, frame.globalSeq)
        }
      }),
    [store, importOrRecoverReplica]
  )

  const getOrCreateClient = useCallback(
    (sessionId: string): ChatWsClient => {
      const existing = clientsRef.current.get(sessionId)
      if (existing) return existing

      const client = new ChatWsClient()
      let connectionEpoch = 0
      const observeFirstAnswerPaint = (runId: string) => {
        const clientTurnId = runClientTurnIdsRef.current.get(runId)
        const timing = clientTurnId ? clientTurnTimingsRef.current.get(clientTurnId) : undefined
        if (!clientTurnId || !timing || timing.sessionId !== sessionId) return
        clearTurnTiming(runId, runClientTurnIdsRef.current, clientTurnTimingsRef.current)
        const epoch = connectionEpoch
        afterNextBrowserPaint(() => {
          if (epoch !== connectionEpoch || !windowCoordinatorRef.current.isOwner(sessionId)) return
          const elapsedMs = Math.min(30 * 60 * 1000, monotonicNow() - timing.startedAt)
          void client.request({
            id: crypto.randomUUID(), method: 'vestry/latencyObservation',
            params: { runId, clientTurnId, milestone: 'browser_first_agent_message_paint',
              elapsedMs: Math.max(0, Number(elapsedMs.toFixed(3))) },
          }).catch(error => console.debug('[vestry] first-paint observation was not delivered', error))
        })
      }
      const handlers: ChatWsHandlers = {
        onSidecarEnvelope: (envelope) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          const activeStore = storeRef.current
          if (!activeStore) return
          activeStore.ingestSidecarEnvelope(sessionId, envelope)
          const event = envelope.event
          if (event.event === 'answer_document' && !replayingSessionIdsRef.current.has(sessionId)) {
            const published = activeStore.getSnapshot(sessionId).messages.some(message =>
              message.attribution?.run_id === event.run_id && message.document?.digest === event.document.digest)
            if (published) observeFirstAnswerPaint(event.run_id)
          }
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'sidecar',
            envelope,
          } satisfies ChatThreadFrame)
          if (isChatSessionAttentionEvent(envelope.event.event)) {
            if (replayingSessionIdsRef.current.has(sessionId)) {
              replayAttentionSessionIdsRef.current.add(sessionId)
            } else {
              invalidateChatSessionList()
            }
          }
        },
        onCanonicalNotification: (message, globalSeq) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          storeRef.current?.ingestCanonical(sessionId, message, globalSeq)
          // Followers receive the whole replay in its committed replica.
          if (replayingSessionIdsRef.current.has(sessionId)) return
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'canonical',
            message,
            globalSeq,
          } satisfies ChatThreadFrame)
          if (message.type === 'item/agentMessage/delta') observeFirstAnswerPaint(message.turnId)
        },
        onTransientNotification: (notification) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          storeRef.current?.ingestTransientCanonical(sessionId, notification)
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'transient', notification,
          } satisfies ChatThreadFrame)
          if (notification.type === 'item/agentMessage/delta') observeFirstAnswerPaint(notification.turnId)
        },
        onThreadReverted: (sequence) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          requireOwnerReplay(sessionId)
          replayingSessionIdsRef.current.add(sessionId)
          store.beginReplay(sessionId, sequence)
        },
        onReplayComplete: async (seq, history, reportProgress) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          const activeStore = storeRef.current
          if (!activeStore) return

          const epoch = connectionEpoch
          const replayCompleted = await activeStore.completeReplayAsync(
            sessionId,
            seq,
            () => epoch === connectionEpoch && windowCoordinatorRef.current.isOwner(sessionId),
            reportProgress
          )
          if (!replayCompleted) return
          if (storeRef.current !== activeStore || !windowCoordinatorRef.current.isOwner(sessionId))
            return
          if (history) activeStore.setHistoryPagination(sessionId, {
            ...history, isLoading: false, error: null,
          })
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'replica',
            replica: activeStore.exportReplica(sessionId),
          } satisfies ChatThreadFrame)
          replayingSessionIdsRef.current.delete(sessionId)
          if (!turnQueueRef.current.snapshot(sessionId).supported) {
            completeOwnerReplay(sessionId)
          } else {
            void turnQueueRef.current
              .recoverAfterReplayForTransport(sessionId)
              .then((route) => {
                if (route?.kind === 'start') {
                  void startClaimedSubmissionRef.current(sessionId, route.submission)
                } else if (route?.kind === 'steer') {
                  void sendSteerRef.current(sessionId, route)
                }
              })
              .catch(() => undefined)
              .finally(() => completeOwnerReplay(sessionId))
          }
          if (replayAttentionSessionIdsRef.current.delete(sessionId)) {
            // Historical attention is already represented by the server summary;
            // one refresh after the replay is sufficient regardless of event count.
            invalidateChatSessionList()
          }
        },
        onSessionState: (message) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          turnQueueRef.current.reconcileActiveTurn(sessionId, message.active_turn_id ?? null)
          storeRef.current?.applySessionState(sessionId, message)
        },
        onItemStarted: (message) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          if (message.item.type !== 'userMessage') return
          turnQueueRef.current.observeTurnStarted(sessionId, message.turnId, message.item.clientId,
            replayingSessionIdsRef.current.has(sessionId))
          const clientTurnId = message.item.clientId
          const timing = clientTurnId ? clientTurnTimingsRef.current.get(clientTurnId) : undefined
          if (clientTurnId && timing?.sessionId === sessionId) {
            runClientTurnIdsRef.current.set(message.turnId, clientTurnId)
          }
        },
        onItemCompleted: (message) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          if (message.item.type !== 'userMessage') return
          turnQueueRef.current.commitSteer(sessionId, message.item.clientId)
        },
        onTurnStarted: (message) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          if (!replayingSessionIdsRef.current.has(sessionId))
            turnQueueRef.current.observeTurnStarted(sessionId, message.turn.id)
          const snapshot = storeRef.current?.getSnapshot(sessionId)
          if (snapshot?.historyReady) {
            const key = `${message.turn.id}:started`
            if (!reportedTelemetryKeysRef.current.has(key)) {
              reportedTelemetryKeysRef.current.add(key)
              captureTelemetryEvent('chat_run_started')
            }
          }
        },
        onTurnCompleted: (message) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          if (message.turn.status === 'inProgress') return
          reportTurnCompletedTelemetry(sessionId, message, storeRef.current ?? store, reportedTelemetryKeysRef.current)
          handleTerminalAttention(
            sessionId,
            message.turn.status,
            replayingSessionIdsRef.current,
            replayAttentionSessionIdsRef.current
          )
          clearTurnTiming(
            message.turn.id,
            runClientTurnIdsRef.current,
            clientTurnTimingsRef.current
          )
          void turnQueueRef.current
            .settleForTransport(sessionId, message.turn.id, message.turn.status, replayingSessionIdsRef.current.has(sessionId))
            .then((settlement) => {
              if (settlement?.next) {
                void startClaimedSubmissionRef.current(sessionId, settlement.next)
              }
            })
          if (
            currentSessionIdRef.current !== sessionId &&
            !replayingSessionIdsRef.current.has(sessionId)
          ) {
            client.close()
          }
        },
        onProtocolViolation: (error, runId, globalSeq) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          storeRef.current?.reportProtocolViolation(sessionId, runId, error.message, globalSeq)
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'protocol-failure',
            runId,
            message: error.message,
            globalSeq,
          } satisfies ChatThreadFrame)
        },
        onBootstrapError: (error) => {
          if (!windowCoordinatorRef.current.isOwner(sessionId)) return
          const activeStore = storeRef.current
          if (!activeStore) return
          activeStore.failReplay(sessionId, 'Unable to load this conversation. Please try again.',
            !(error instanceof ChatWsRequestError))
          replayingSessionIdsRef.current.delete(sessionId)
          completeOwnerReplay(sessionId)
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'replica', replica: activeStore.exportReplica(sessionId),
          } satisfies ChatThreadFrame)
        },
        onStatusChange: (nextStatus) => {
          connectionEpoch += 1
          if (nextStatus === 'connecting') {
            if (client.getLastSeq() > 0 && !store.getSnapshot(sessionId).historyReady) {
              client.resetSessionSeq(sessionId)
              store.beginReplay(sessionId, store.getSnapshot(sessionId).historyRevision)
            }
            // Every socket open starts with an after_seq replay, including the
            // transport's own automatic reconnects.
            replayingSessionIdsRef.current.add(sessionId)
            requireOwnerReplay(sessionId)
          }
          if (nextStatus === 'open') storeRef.current?.resumeEvidenceReads(sessionId)
          if (currentSessionIdRef.current === sessionId) setStatus(nextStatus)
        },
      }
      client.setHandlers(handlers)
      clientsRef.current.set(sessionId, client)
      return client
    },
    [completeOwnerReplay, requireOwnerReplay, store]
  )

  useEffect(() => {
    disposedRef.current = false
    return () => {
      disposedRef.current = true
      for (const client of clientsRef.current.values()) client.close()
      clientsRef.current.clear()
      activeClientRef.current = null
      replayingSessionIdsRef.current.clear()
      replayAttentionSessionIdsRef.current.clear()
      clientTurnTimingsRef.current.clear()
      runClientTurnIdsRef.current.clear()
      reportedTelemetryKeysRef.current.clear()
      for (const gate of ownerReplayGatesRef.current.values()) gate.resolve()
      ownerReplayGatesRef.current.clear()
      turnQueueRef.current.dispose()
      windowCoordinatorRef.current.dispose()
    }
  }, [])

  const connectOwner = useCallback(
    (sessionId: string) => {
      const activeStore = storeRef.current
      if (!activeStore || !windowCoordinatorRef.current.isOwner(sessionId)) return
      const client = getOrCreateClient(sessionId)
      if (currentSessionIdRef.current === sessionId) activeClientRef.current = client
      const clientStatus = client.getStatus?.() ?? 'idle'
      if (currentSessionIdRef.current === sessionId) setStatus(clientStatus)
      if (clientStatus === 'open') {
        // `open` only means the socket handshake completed. A newly opened
        // socket can still be replaying its after_seq snapshot, so it must not
        // release queued mutations until onReplayComplete establishes the
        // snapshot + live-subscription boundary.
        if (
          !replayingSessionIdsRef.current.has(sessionId) &&
          activeStore.getSnapshot(sessionId).historyReady
        ) {
          completeOwnerReplay(sessionId)
        }
        return
      }
      if (clientStatus === 'connecting') return

      requireOwnerReplay(sessionId)
      const snapshot = activeStore.getSnapshot(sessionId)
      const warm = snapshot.historyReady
      replayingSessionIdsRef.current.add(sessionId)
      replayAttentionSessionIdsRef.current.delete(sessionId)
      if (!warm) {
        client.resetSessionSeq(sessionId)
        activeStore.beginReplay(sessionId)
      }
      // The transport records connection failures and owns their retry timer.
      void client.connect(sessionId, 0).catch(() => {})
    },
    [completeOwnerReplay, getOrCreateClient, requireOwnerReplay]
  )
  connectOwnerRef.current = connectOwner
  refreshSnapshotRef.current = (sessionId) => {
    const pending = refreshingSnapshotsRef.current.get(sessionId)
    if (pending) return pending
    const recovery = (async () => {
      requireOwnerReplay(sessionId)
      clientsRef.current.get(sessionId)?.close()
      store.beginReplay(sessionId, store.getSnapshot(sessionId).historyRevision)
      connectOwner(sessionId)
      await waitForOwnerReplay(sessionId)
      return store.exportReplica(sessionId)
    })().finally(() => {
      if (refreshingSnapshotsRef.current.get(sessionId) === recovery)
        refreshingSnapshotsRef.current.delete(sessionId)
    })
    refreshingSnapshotsRef.current.set(sessionId, recovery)
    return recovery
  }

  useEffect(() => {
    const previous = replacedStoreRef.current
    if (!previous) return
    replacedStoreRef.current = null
    const sessionIds = new Set(clientsRef.current.keys())
    if (currentSessionIdRef.current) sessionIds.add(currentSessionIdRef.current)
    recoveringTranscriptsRef.current.clear()
    refreshingSnapshotsRef.current.clear()
    previous.clearAll()
    for (const sessionId of sessionIds) void recoverTranscriptRef.current(sessionId)
  }, [store])

  useEffect(
    () =>
      windowCoordinatorRef.current.subscribeRoles((sessionId, role) => {
        if (role === 'owner') {
          requireOwnerReplay(sessionId)
          connectOwnerRef.current(sessionId)
        } else {
          // The Web Lock lease and its transport have the same lifetime.
          clientsRef.current.get(sessionId)?.close()
          completeOwnerReplay(sessionId)
          if (currentSessionIdRef.current === sessionId) activeClientRef.current = null
        }
      }),
    [completeOwnerReplay, requireOwnerReplay]
  )

  const connect = useCallback(
    (sessionId: string) => {
      const activeStore = storeRef.current
      if (!activeStore) return
      const previousSessionId = currentSessionIdRef.current
      currentSessionIdRef.current = sessionId
      activeStore.setActiveSession(sessionId)
      void queueReadyRef.current.then(async () => {
        if (disposedRef.current) return
        if (previousSessionId && previousSessionId !== sessionId) {
          const previousSnapshot = activeStore.getSnapshot(previousSessionId)
          if (!previousSnapshot.isProcessing) {
            void windowCoordinatorRef.current.releaseThread(previousSessionId)
          }
        }

        const role = await windowCoordinatorRef.current.ensureThreadRole(sessionId)
        if (disposedRef.current) return
        if (role === 'owner') {
          connectOwner(sessionId)
          return
        }
        clientsRef.current.get(sessionId)?.close()
        if (currentSessionIdRef.current === sessionId) {
          activeClientRef.current = null
          setStatus('open')
        }
        const retryingHistory = Boolean(activeStore.getSnapshot(sessionId).historyError)
        const replica =
          await windowCoordinatorRef.current.requestThreadSnapshot<ChatTranscriptReplica>(sessionId)
        if (retryingHistory && replica.snapshot.historyError) {
          await recoverTranscriptRef.current(sessionId)
        } else {
          await importOrRecoverReplica(sessionId, replica)
        }
      })
    },
    [connectOwner, importOrRecoverReplica]
  )

  const userInput = useCallback(
    (
      submission: ChatTurnSubmission
    ): Extract<ChatClientRequest, { method: 'turn/start' }>['params']['input'] => [
      { type: 'text', text: submission.query },
      ...submission.mentions.map((mention) => ({
        type: 'mention' as const,
        name: mention.label_snapshot,
        path: chatMentionPath(mention),
      })),
      ...(submission.images ?? []).map((image) => ({
        type: 'image' as const,
        id: image.id,
        name: image.name,
        detail: image.detail,
        mediaType: image.mediaType,
        sourceId: image.sourceId,
        relativePath: image.relativePath,
        sha256: image.sha256,
        byteLength: image.byteLength,
        contentHref: image.contentHref,
      })),
      ...(submission.files ?? []).map((file) => ({
        type: 'file' as const,
        id: file.id,
        name: file.name,
        mediaType: file.mediaType,
        sourceId: file.sourceId,
        relativePath: file.relativePath,
        sha256: file.sha256,
        byteLength: file.byteLength,
        contentHref: file.contentHref,
      })),
    ],
    []
  )

  const requestStart = useCallback(
    (client: ChatWsClient, sessionId: string, submission: ChatTurnSubmission) => {
      const missionIntent = me?.capabilities?.financialMissions
        ? submission.financialMissionIntent
        : undefined
      return client.request<{ turn: ChatTurnWire; replayed?: boolean }>({
        id: crypto.randomUUID(),
        method: 'turn/start',
        params: {
          threadId: sessionId,
          clientUserMessageId: submission.clientUserMessageId,
          input: userInput(submission),
          model: submission.model,
          effort: submission.effort,
          responsesapiClientMetadata: {
            ...(submission.currentRoute ? { current_route: submission.currentRoute } : {}),
            ...(missionIntent
              ? {
                  financial_mission_mode: missionIntent.mode,
                  ...(missionIntent.sourceId
                    ? { financial_mission_source_id: missionIntent.sourceId }
                    : {}),
                }
              : {}),
            enable_web_search: 'true',
            client_sent_at_ms: String(Date.now()),
          },
        },
      })
    },
    [userInput, me?.capabilities?.financialMissions]
  )

  const startClaimedSubmission = useCallback(
    async (
      sessionId: string,
      submission: ChatTurnSubmission
    ): Promise<boolean> => {
      if (!windowCoordinatorRef.current.isOwner(sessionId)) return false
      const client = getOrCreateClient(sessionId)
      store.startLocalTurn(sessionId, localInput(submission))
      windowCoordinatorRef.current.publishThreadFrame(sessionId, {
        kind: 'local-start',
        submission,
      } satisfies ChatThreadFrame)
      clientTurnTimingsRef.current.set(submission.clientUserMessageId, {
        sessionId,
        startedAt: monotonicNow(),
      })
      try {
        const result = await requestStart(client, sessionId, submission)
        if (result.replayed) {
          turnQueueRef.current.acknowledgeInputReceipt(sessionId, submission.clientUserMessageId)
          void recoverTranscriptRef.current(sessionId)
          return true
        }
        turnQueueRef.current.resolveStart(sessionId, submission, result.turn.id)
        return true
      } catch (error) {
        const retained = handleStartRequestFailure(
          sessionId,
          submission,
          error,
          turnQueueRef.current,
          store
        )
        if (retained) void recoverTranscriptRef.current(sessionId)
        return retained
      }
    },
    [getOrCreateClient, requestStart, store]
  )
  startClaimedSubmissionRef.current = startClaimedSubmission

  const sendSteer = useCallback(
    async (sessionId: string, route: ChatSteerRoute): Promise<boolean> => {
      const { submission } = route
      const id = submission.clientUserMessageId
      const queue = turnQueueRef.current
      const coordinator = windowCoordinatorRef.current
      const discardProjection = () => {
        store.rejectLocalSteer(sessionId, id)
        coordinator.publishThreadFrame(sessionId, {
          kind: 'local-steer-rejected', clientUserMessageId: id,
        } satisfies ChatThreadFrame)
      }
      const sendToTurn = async (target: ChatSteerRoute): Promise<boolean> => {
        if (!coordinator.isOwner(sessionId)) return false
        store.stageLocalSteer(sessionId, localInput(submission), target.turnId)
        coordinator.publishThreadFrame(sessionId, {
          kind: 'local-steer', submission, turnId: target.turnId,
        } satisfies ChatThreadFrame)
        try {
          const result = await getOrCreateClient(sessionId).request<{ replayed?: boolean }>({
            id: crypto.randomUUID(), method: 'turn/steer',
            params: {
              threadId: sessionId, expectedTurnId: target.turnId,
              clientUserMessageId: id, input: userInput(submission),
            },
          })
          if (result.replayed) {
            queue.acknowledgeInputReceipt(sessionId, id)
            void recoverTranscriptRef.current(sessionId)
          } else {
            queue.resolveSteer(sessionId, id)
          }
          return true
        } catch (error) {
          if (error instanceof ChatWsRequestError && error.isMissingActiveTurn('turn/steer')) {
            const next = queue.rerouteSteerAsStart(sessionId, id)
            discardProjection()
            store.reconcileMissingActiveTurn(sessionId, target.turnId)
            coordinator.publishThreadFrame(sessionId, {
              kind: 'local-missing-active-turn', turnId: target.turnId,
            } satisfies ChatThreadFrame)
            return next ? startClaimedSubmission(sessionId, next) : false
          }
          const actualTurnId = mismatchedSteerTurnId(error)
          if (target === route && actualTurnId && actualTurnId !== target.turnId) {
            const rebound = queue.rebindPendingSteer(sessionId, id, actualTurnId)
            discardProjection()
            return rebound ? sendToTurn(rebound) : false
          }
          queue.rejectSteer(sessionId, id)
          if (!actualTurnId && mutationOutcomeUnknown(error)) {
            void recoverTranscriptRef.current(sessionId)
            return true
          }
          discardProjection()
          return false
        }
      }
      return sendToTurn(route)
    },
    [getOrCreateClient, startClaimedSubmission, store, userInput]
  )
  sendSteerRef.current = sendSteer

  const submitTurnAsOwner = useCallback(
    async (
      sessionId: string,
      submission: ChatTurnSubmission
    ): Promise<'start' | 'steer' | 'queued' | 'failed'> => {
      await queueReadyRef.current
      const active = store.peekActiveRun(sessionId)
      if (active?.runId && !turnQueueRef.current.snapshot(sessionId).activeTurnId) {
        turnQueueRef.current.observeTurnStarted(sessionId, active.runId, active.requestId)
      }
      const route = await turnQueueRef.current.routeForTransport(sessionId, submission)
      if (!route) return 'queued'
      if (route.kind === 'start') {
        const accepted = await startClaimedSubmission(sessionId, submission)
        return accepted ? 'start' : 'failed'
      }
      if (route.kind === 'queued') return 'queued'
      void sendSteer(sessionId, route)
      return 'steer'
    },
    [sendSteer, startClaimedSubmission, store]
  )

  const forkThreadAsOwner = useCallback(
    async (sessionId: string, attachmentSourceIds: string[] = []): Promise<string> => {
      const client = getOrCreateClient(sessionId)
      const result = await client.request<{ thread: { id: string } }>({
        id: crypto.randomUUID(),
        method: 'thread/fork',
        params: {
          threadId: sessionId,
          attachmentSourceIds,
          excludeTurns: true,
        },
      })
      return result.thread.id
    },
    [getOrCreateClient]
  )

  const steerQueuedTurnAsOwner = useCallback(
    async (sessionId: string, clientUserMessageId: string): Promise<boolean> => {
      await queueReadyRef.current
      const active = store.peekActiveRun(sessionId)
      if (active?.runId && !turnQueueRef.current.snapshot(sessionId).activeTurnId) {
        turnQueueRef.current.observeTurnStarted(sessionId, active.runId, active.requestId)
      }
      const route = await turnQueueRef.current.claimQueuedSteerForTransport(
        sessionId,
        clientUserMessageId
      )
      if (!route) return false
      return sendSteer(sessionId, route)
    },
    [sendSteer, store]
  )

  const retryQueuedTurnAsOwner = useCallback(
    async (sessionId: string, clientUserMessageId: string): Promise<boolean> => {
      await queueReadyRef.current
      const route = await turnQueueRef.current.retryForTransport(sessionId, clientUserMessageId)
      if (!route) return false
      if (route.kind === 'start') return startClaimedSubmission(sessionId, route.submission)
      if (route.kind === 'steer') return sendSteer(sessionId, route)
      return false
    },
    [sendSteer, startClaimedSubmission]
  )

  const resumeQueuedTurnsAsOwner = useCallback(
    async (sessionId: string): Promise<void> => {
      await queueReadyRef.current
      const next = await turnQueueRef.current.resumeInterruptedForTransport(sessionId)
      if (next) await startClaimedSubmission(sessionId, next)
    },
    [startClaimedSubmission]
  )

  const reorderQueuedTurnsAsOwner = useCallback(
    async (sessionId: string, orderedIds: readonly string[]): Promise<void> => {
      await queueReadyRef.current
      await turnQueueRef.current.reorderForMutation(sessionId, orderedIds)
    },
    []
  )

  const restoreQueuedTurnAsOwner = useCallback(
    async (sessionId: string, index: number, submission: ChatTurnSubmission): Promise<void> => {
      await queueReadyRef.current
      await turnQueueRef.current.restoreQueuedForMutation(sessionId, index, submission)
    },
    []
  )

  const removeQueuedTurnAsOwner = useCallback(
    async (sessionId: string, clientUserMessageId: string) => {
      await queueReadyRef.current
      return turnQueueRef.current.removeQueuedForMutation(sessionId, clientUserMessageId)
    },
    []
  )

  const deleteQueuedTurnAsOwner = useCallback(
    async (sessionId: string, clientUserMessageId: string): Promise<void> => {
      await queueReadyRef.current
      const deleted = await turnQueueRef.current.deleteForTransport(
        sessionId,
        clientUserMessageId,
        (submission) =>
          discardChatAttachments(sessionId, [
            ...(submission.images ?? []),
            ...(submission.files ?? []),
          ])
      )
      if (!deleted) return
      if (deleted.next) await startClaimedSubmission(sessionId, deleted.next)
    },
    [startClaimedSubmission]
  )

  const setQueueingPreferenceAsOwner = useCallback(
    async (sessionId: string, preference: ChatQueueingPreference): Promise<void> => {
      await queueReadyRef.current
      await turnQueueRef.current.setQueueingPreferenceForMutation(sessionId, preference)
    },
    []
  )

  const interruptTurnAsOwner = useCallback(
    async (sessionId: string): Promise<void> => {
      await queueReadyRef.current
      const client = getOrCreateClient(sessionId)
      const active = store.peekActiveRun(sessionId)
      if (active?.runId && !turnQueueRef.current.snapshot(sessionId).activeTurnId) {
        turnQueueRef.current.observeTurnStarted(sessionId, active.runId, active.requestId)
      }
      const queueSnapshot = turnQueueRef.current.snapshot(sessionId)
      if (queueSnapshot.interruptPending) return
      if (!active && !queueSnapshot.activeTurnId && !store.getSnapshot(sessionId).isProcessing) {
        return
      }
      turnQueueRef.current.beginInterrupt(sessionId)
      const targetTurnId =
        active?.runId ?? turnQueueRef.current.snapshot(sessionId).activeTurnId ?? ''
      try {
        await client.request<Record<string, never>>({
          id: crypto.randomUUID(),
          method: 'turn/interrupt',
          params: {
            threadId: sessionId,
            turnId: targetTurnId,
          },
        })
        if (!targetTurnId) {
          turnQueueRef.current.endInterruptRequest(sessionId)
        }
      } catch (error) {
        turnQueueRef.current.endInterruptRequest(sessionId)
        if (error instanceof ChatWsRequestError && error.isMissingActiveTurn('turn/interrupt')) {
          turnQueueRef.current.settle(sessionId, targetTurnId, 'interrupted')
          store.reconcileMissingActiveTurn(sessionId, targetTurnId)
          windowCoordinatorRef.current.publishThreadFrame(sessionId, {
            kind: 'local-missing-active-turn',
            turnId: targetTurnId,
          } satisfies ChatThreadFrame)
          return
        }
        throw error
      }
    },
    [getOrCreateClient, store]
  )

  const sendToolPermissionAsOwner = useCallback(
    async (
      sessionId: string,
      params: Extract<ChatClientRequest, { method: 'vestry/toolPermission/resolve' }>['params']
    ): Promise<void> => {
      const client = getOrCreateClient(sessionId)
      await client.request({
        id: crypto.randomUUID(),
        method: 'vestry/toolPermission/resolve',
        params,
      })
    },
    [getOrCreateClient]
  )

  ownerIntentHandlerRef.current = async (sessionId, intent) => {
    // Server mutations require the replay snapshot and live subscription.
    // Interrupt remains immediate; removing/restoring a local queued draft only
    // needs queueReady and its mutation lock, including during replay recovery.
    if (intent.kind !== 'interrupt' && intent.kind !== 'remove-queued' && intent.kind !== 'restore-queued') {
      await waitForOwnerReplay(sessionId)
    }
    if (disposedRef.current || !windowCoordinatorRef.current.isOwner(sessionId)) {
      throw new Error('Chat ownership changed before the operation was admitted.')
    }
    switch (intent.kind) {
      case 'history-page':
        return getOrCreateClient(sessionId).request<ChatHistoryPage>({
          id: crypto.randomUUID(), method: 'thread/turns/list',
          params: { threadId: sessionId, beforeSequence: intent.payload.beforeSequence },
        })
      case 'submit':
        return submitTurnAsOwner(sessionId, intent.payload)
      case 'revert': {
        const { beforeTurnId } = intent.payload
        const previous = localReverts.current.get(sessionId)
        if (previous?.beforeTurnId === beforeTurnId) return previous.done
        const revert = async () => {
          const previousRevision = store.getSnapshot(sessionId).historyRevision
          const { historyRevision } = await getOrCreateClient(sessionId).request<{ historyRevision: number }>({
            id: crypto.randomUUID(), method: 'thread/revert',
            params: { threadId: sessionId, beforeTurnId },
          }).catch(async (error: unknown) => {
            if (mutationOutcomeUnknown(error)) {
              if (store.getSnapshot(sessionId).historyRevision > previousRevision)
                await waitForOwnerReplay(sessionId)
              else await refreshSnapshotRef.current(sessionId)
            }
            throw error
          })
          // The RPC reply and the ordered history stream can arrive in either order.
          while (true) {
            if (disposedRef.current || !windowCoordinatorRef.current.isOwner(sessionId))
              throw new Error('Chat ownership changed during edit.')
            const snapshot = store.getSnapshot(sessionId)
            if (snapshot.historyError) throw new Error(snapshot.historyError)
            if (snapshot.historyReady && snapshot.historyRevision >= historyRevision) return
            requireOwnerReplay(sessionId)
            await waitForOwnerReplay(sessionId)
          }
        }
        const done = previous ? previous.done.then(revert, revert) : revert()
        localReverts.current.set(sessionId, { beforeTurnId, done })
        try {
          return await done
        } finally {
          if (localReverts.current.get(sessionId)?.done === done) localReverts.current.delete(sessionId)
        }
      }
      case 'fork':
        return forkThreadAsOwner(sessionId, intent.payload.attachmentSourceIds)
      case 'interrupt':
        return interruptTurnAsOwner(sessionId)
      case 'steer-queued':
        return steerQueuedTurnAsOwner(sessionId, intent.payload.clientUserMessageId)
      case 'retry-queued':
        return retryQueuedTurnAsOwner(sessionId, intent.payload.clientUserMessageId)
      case 'resume-queue':
        return resumeQueuedTurnsAsOwner(sessionId)
      case 'reorder-queue':
        return reorderQueuedTurnsAsOwner(sessionId, intent.payload.orderedIds)
      case 'restore-queued':
        return restoreQueuedTurnAsOwner(sessionId, intent.payload.index, intent.payload.submission)
      case 'remove-queued':
        return removeQueuedTurnAsOwner(sessionId, intent.payload.clientUserMessageId)
      case 'delete-queued':
        return deleteQueuedTurnAsOwner(sessionId, intent.payload.clientUserMessageId)
      case 'set-queueing-preference':
        return setQueueingPreferenceAsOwner(sessionId, intent.payload.preference)
      case 'tool-permission':
        return sendToolPermissionAsOwner(sessionId, intent.payload)
    }
  }

  const requestOwnerIntent = useCallback(
    async <TResult,>(sessionId: string, intent: ChatOwnerIntent): Promise<TResult> => {
      await queueReadyRef.current
      if (disposedRef.current || !actorId) throw new Error('Chat account changed during submission.')
      return windowCoordinatorRef.current.requestIntent<TResult>(sessionId, intent)
    },
    [me?.id]
  )

  const loadOlderHistory = useCallback(async (sessionId: string): Promise<void> => {
    const { historyPagination: history, historyRevision, historyReady } = store.getSnapshot(sessionId)
    if (!historyReady || !history.hasMore || history.isLoading || history.beforeSequence === null) return
    const loading = { ...history, isLoading: true, error: null }
    store.setHistoryPagination(sessionId, loading)
    const isCurrent = () => store.getSnapshot(sessionId).historyPagination === loading
    try {
      const page = await requestOwnerIntent<ChatHistoryPage>(sessionId, {
        kind: 'history-page', payload: { beforeSequence: history.beforeSequence },
      })
      if (!isCurrent()) return
      if (page.historyRevision !== historyRevision) {
        throw new Error('Conversation changed while loading earlier messages. Please retry.')
      }
      const state = parseChatSessionState(page.sessionState)
      if (state.session_id !== sessionId) {
        const error = new Error('Chat history page belongs to a different conversation')
        captureTelemetryError(error, 'chat_ws_protocol_invalid', { session_id: sessionId, method: 'thread/turns/list' })
        throw error
      }
      await store.prependHistoryPage(
        sessionId,
        ChatWsClient.parseHistoryNotifications(page.notifications, sessionId),
        state,
        historyRevision
      )
      if (!isCurrent()) return
      store.setHistoryPagination(sessionId, {
        beforeSequence: page.beforeSequence, hasMore: page.hasMore, isLoading: false, error: null,
      })
    } catch (error) {
      if (!isCurrent()) return
      store.setHistoryPagination(sessionId, {
        ...history, isLoading: false,
        error: error instanceof Error ? error.message : 'Unable to load earlier messages.',
      })
    }
  }, [requestOwnerIntent, store])

  const submitTurn = useCallback(
    async (sessionId: string, submission: ChatTurnSubmission) => {
      try {
        return await requestOwnerIntent<'start' | 'steer' | 'queued' | 'failed'>(sessionId, {
          kind: 'submit', payload: submission,
        })
      } catch (error) {
        if (!mutationOutcomeUnknown(error) || !me?.id) throw error
        // A missing owner reply does not prove the operation was rejected.
        // Keep its identity in the same durable queue and replay before retrying.
        await turnQueueRef.current.retainFailedSubmission(me.id, sessionId, submission)
        void recoverTranscriptRef.current(sessionId)
        return 'start' as const
      }
    },
    [me?.id, requestOwnerIntent]
  )

  const revertThread = useCallback(
    (sessionId: string, beforeTurnId: string) => requestOwnerIntent<void>(sessionId, {
      kind: 'revert', payload: { beforeTurnId },
    }), [requestOwnerIntent]
  )

  const forkThread = useCallback(
    (sessionId: string, attachmentSourceIds: string[] = []) =>
      requestOwnerIntent<string>(sessionId, {
        kind: 'fork',
        payload: { attachmentSourceIds },
      }),
    [requestOwnerIntent]
  )

  const interruptTurn = useCallback(
    async (sessionId: string): Promise<void> => {
      await queueReadyRef.current
      const queue = turnQueueRef.current.snapshot(sessionId)
      if (
        !store.peekActiveRun(sessionId) &&
        !queue.activeTurnId &&
        !queue.startPending &&
        !queue.interruptPending
      )
        return
      await requestOwnerIntent<void>(sessionId, {
        kind: 'interrupt',
        payload: {},
      })
    },
    [requestOwnerIntent, store]
  )

  const steerQueuedTurn = useCallback(
    (sessionId: string, clientUserMessageId: string) =>
      requestOwnerIntent<boolean>(sessionId, {
        kind: 'steer-queued',
        payload: { clientUserMessageId },
      }),
    [requestOwnerIntent]
  )

  const retryQueuedTurn = useCallback(
    (sessionId: string, clientUserMessageId: string) =>
      requestOwnerIntent<boolean>(sessionId, {
        kind: 'retry-queued',
        payload: { clientUserMessageId },
      }),
    [requestOwnerIntent]
  )

  const resumeQueuedTurns = useCallback(
    (sessionId: string) =>
      requestOwnerIntent<void>(sessionId, {
        kind: 'resume-queue',
        payload: {},
      }),
    [requestOwnerIntent]
  )

  const reorderQueuedTurns = useCallback(
    (sessionId: string, orderedIds: readonly string[]) =>
      requestOwnerIntent<void>(sessionId, {
        kind: 'reorder-queue',
        payload: { orderedIds },
      }),
    [requestOwnerIntent]
  )

  const restoreQueuedTurn = useCallback(
    (sessionId: string, index: number, submission: ChatTurnSubmission) =>
      requestOwnerIntent<void>(sessionId, {
        kind: 'restore-queued',
        payload: { index, submission },
      }),
    [requestOwnerIntent]
  )

  const removeQueuedTurn = useCallback(
    (sessionId: string, clientUserMessageId: string) =>
      requestOwnerIntent<{
        index: number
        submission: ChatTurnSubmission
      } | null>(sessionId, {
        kind: 'remove-queued',
        payload: { clientUserMessageId },
      }),
    [requestOwnerIntent]
  )

  const deleteQueuedTurn = useCallback(
    (sessionId: string, clientUserMessageId: string) =>
      requestOwnerIntent<void>(sessionId, {
        kind: 'delete-queued',
        payload: { clientUserMessageId },
      }),
    [requestOwnerIntent]
  )

  const setQueueingPreference = useCallback(
    (sessionId: string, preference: ChatQueueingPreference) =>
      requestOwnerIntent<void>(sessionId, {
        kind: 'set-queueing-preference',
        payload: { preference },
      }),
    [requestOwnerIntent]
  )

  const sendToolPermission = useCallback(
    async (
      params: Extract<ChatClientRequest, { method: 'vestry/toolPermission/resolve' }>['params']
    ): Promise<void> => {
      const sessionId = currentSessionIdRef.current
      if (!sessionId) return
      await requestOwnerIntent<void>(sessionId, {
        kind: 'tool-permission',
        payload: params,
      })
    },
    [requestOwnerIntent]
  )

  const value = useMemo<ChatStreamContextValue>(
    () => ({
      status,
      store,
      turnQueue: turnQueueRef.current,
      connect,
      loadOlderHistory,
      submitTurn,
      forkThread,
      revertThread,
      interruptTurn,
      steerQueuedTurn,
      retryQueuedTurn,
      resumeQueuedTurns,
      reorderQueuedTurns,
      restoreQueuedTurn,
      removeQueuedTurn,
      deleteQueuedTurn,
      setQueueingPreference,
      sendToolPermission,
    }),
    [
      status,
      store,
      connect,
      loadOlderHistory,
      submitTurn,
      forkThread,
      revertThread,
      interruptTurn,
      steerQueuedTurn,
      retryQueuedTurn,
      resumeQueuedTurns,
      reorderQueuedTurns,
      restoreQueuedTurn,
      removeQueuedTurn,
      deleteQueuedTurn,
      setQueueingPreference,
      sendToolPermission,
    ]
  )

  return <ChatStreamContext.Provider value={value}>{children}</ChatStreamContext.Provider>
}
