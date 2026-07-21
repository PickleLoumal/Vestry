/**
 * Rebuild a chat transcript from the append-only runtime event log (VES-168
 * b-build-from-events).
 *
 * This is the event-sourced counterpart to {@link buildChatHistoryFromHistory}
 * (which reads the REST `/history` projection). The backend replays the active
 * chain (Phase A filtering) as `{globalSeq, event}` envelopes in `global_seq`
 * order; we fold them back into `ChatMessage[]` through the SAME projector +
 * effect applier used for live streaming, guaranteeing replay/live parity.
 *
 * Runs are delimited by `run_started` .. (`run_completed` | `run_failed`). The
 * last run may be in-flight (no terminal): its loading row stays `isLoading`
 * and its projection state is returned so the resident store can keep tailing
 * live events into the same row (deduped by `global_seq`).
 */

import type { RuntimeEnvelope, RuntimeStreamEvent } from '@/shared/api/streaming'
import { type ChatPageAction, chatPageActions, chatPageReducer } from './chatPageReducer'
import { buildLoadingMessage, buildUserMessage } from './chatStreamUtils'
import type { ChatMention } from './mentions/types'
import {
  type RuntimeEventProjectionState,
  applyProjectionEffects,
  createRuntimeEventProjectionState,
  projectRuntimeEvent,
} from './runtimeEventProjector'
import type { ChatMessage } from './types'

/** Carried forward for a turn still running server-side when replay completed. */
export interface InflightRunRebuild {
  runId: string
  loadingMessageId: number
  userMessageId: number
  thinkingStartTime: number
  projection: RuntimeEventProjectionState
  /** Highest `global_seq` folded in during replay (the live-tail floor). */
  maxSeenGlobalSeq: number
}

export interface ChatHistoryFromEventsResult {
  /** Same shape as {@link buildChatHistoryFromHistory} output. */
  messages: ChatMessage[]
  /** Next free numeric message id after the rebuild. */
  nextMessageId: number
  /** Non-null when the final run had no terminal event. */
  inflightRun: InflightRunRebuild | null
}

type RunStartedEvent = Extract<RuntimeStreamEvent, { event: 'run_started' }>

interface RunGroup {
  runId: string
  started: RunStartedEvent | null
  envelopes: RuntimeEnvelope[]
}

/** Partition the (global_seq-ordered) envelope stream into per-run groups. */
const groupEnvelopesByRun = (envelopes: RuntimeEnvelope[]): RunGroup[] => {
  const groups: RunGroup[] = []
  let current: RunGroup | null = null

  for (const envelope of envelopes) {
    const { event } = envelope
    if (event.event === 'run_started') {
      // A detached tool-permission continuation resumes the same logical run
      // through LangGraph, whose bootstrap emits another run_started. Keep it
      // on the existing row instead of splitting one interaction in two.
      if (current !== null && current.runId === event.run_id) {
        current.envelopes.push(envelope)
        current.started ??= event
        continue
      }
      current = { runId: event.run_id, started: event, envelopes: [envelope] }
      groups.push(current)
      continue
    }
    if (current && current.runId === event.run_id) {
      current.envelopes.push(envelope)
      continue
    }
    // An event without a preceding run_started (e.g. replay window started
    // mid-run): open a synthetic group so its thinking/answer is not dropped.
    current = { runId: event.run_id, started: null, envelopes: [envelope] }
    groups.push(current)
  }

  return groups
}

export const mentionsFromRunStarted = (
  event: RunStartedEvent | null
): ChatMention[] | undefined => {
  const raw = event?.metadata?.mentions
  if (!Array.isArray(raw) || raw.length === 0) {
    return undefined
  }
  // Best-effort: the wire shape mirrors ChatMention. If a future change drops
  // the field, mentions simply degrade (no @-chips) — acceptable per spec.
  return raw as unknown as ChatMention[]
}

const TERMINAL_EVENTS = new Set(['run_completed', 'run_failed'])

/**
 * Fold the active-chain event log into a transcript. Pure (no React/store
 * deps) so it is unit-testable and reusable by the resident store.
 */
export const buildChatHistoryFromEvents = (
  envelopes: RuntimeEnvelope[],
  startingMessageId: number
): ChatHistoryFromEventsResult => {
  let messages: ChatMessage[] = []
  let nextId = startingMessageId
  let inflightRun: InflightRunRebuild | null = null

  const dispatch = (action: ChatPageAction) => {
    messages = chatPageReducer(messages, action)
  }

  const groups = groupEnvelopesByRun(envelopes)

  for (const group of groups) {
    const userMessageId = nextId++
    const loadingMessageId = nextId++

    // Reconstruct the original start instant from the latest reasoning elapsed
    // so an in-flight "Worked for Xs" timer keeps counting from the right base
    // (the wire events carry no wall-clock; reasoning_delta carries elapsed_ms).
    let maxElapsed = 0
    for (const { event } of group.envelopes) {
      if (event.event === 'reasoning_delta' && typeof event.elapsed_ms === 'number') {
        maxElapsed = Math.max(maxElapsed, event.elapsed_ms)
      }
      if (event.event === 'reasoning_window_completed') {
        maxElapsed = Math.max(maxElapsed, event.duration_ms)
      }
    }
    const thinkingStartTime = Date.now() - maxElapsed

    const query = group.started?.input ?? ''
    if (query) {
      dispatch(
        chatPageActions.appendUserMessage(
          buildUserMessage(userMessageId, query, mentionsFromRunStarted(group.started))
        )
      )
    }
    dispatch(
      chatPageActions.appendLoadingMessage(buildLoadingMessage(loadingMessageId, thinkingStartTime))
    )

    let projection = createRuntimeEventProjectionState()
    let terminal: 'completed' | 'failed' | null = null
    let maxSeenGlobalSeq = 0
    let runningElapsed = 0

    for (const { globalSeq, event } of group.envelopes) {
      if (event.event === 'reasoning_delta' && typeof event.elapsed_ms === 'number') {
        runningElapsed = event.elapsed_ms
      }
      if (event.event === 'reasoning_window_completed') {
        runningElapsed = event.duration_ms
      }
      const result = projectRuntimeEvent(event, projection, {
        globalSeq,
        timestamp: thinkingStartTime + runningElapsed,
        elapsedMs: runningElapsed,
      })
      projection = result.state
      if (result.terminal !== null) {
        terminal = result.terminal
      }
      maxSeenGlobalSeq = Math.max(maxSeenGlobalSeq, globalSeq)
      // Replay flushes directly (no throttle) — the rebuild is synchronous.
      applyProjectionEffects(result.effects, {
        dispatch,
        loadingMessageId,
        userMessageId: query ? userMessageId : undefined,
        commitErrorToMessage: true,
      })
    }

    if (terminal === null && TERMINAL_EVENTS.size > 0) {
      // In-flight final run: keep the loading row streaming and hand the
      // projection back so the live tail resumes on the same cursor floor.
      if (query) {
        dispatch(chatPageActions.setMessageInteractionId(userMessageId, group.runId))
      }
      inflightRun = {
        runId: group.runId,
        loadingMessageId,
        userMessageId,
        thinkingStartTime,
        projection,
        maxSeenGlobalSeq,
      }
    } else {
      dispatch(chatPageActions.markSseComplete(loadingMessageId))
    }
  }

  return { messages, nextMessageId: nextId, inflightRun }
}
