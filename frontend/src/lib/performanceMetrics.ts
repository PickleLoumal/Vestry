import type { ProfilerOnRenderCallback } from 'react'

export interface ReactCommitMetric {
  id: string
  phase: 'mount' | 'update' | 'nested-update'
  actualDurationMs: number
  baseDurationMs: number
  commitTimeMs: number
}

export interface ReactPerformanceSnapshot {
  commits: ReactCommitMetric[]
  slowCommitCount: number
  maxActualDurationMs: number
}

export interface RuntimePerformanceSnapshot {
  inputToPaintP95Ms: number | null
  webSocketEventsPerSecond: number
  webSocketProtocolErrors60s: number
  webSocketQueuedOps: number
}

const MAX_REACT_COMMIT_SAMPLES = 300
const SLOW_COMMIT_THRESHOLD_MS = 16
const MAX_INPUT_SAMPLES = 60
const MAX_WEBSOCKET_EVENT_SAMPLES = 600
const MAX_WEBSOCKET_ERROR_SAMPLES = 120
const WEBSOCKET_RATE_WINDOW_MS = 10_000
const WEBSOCKET_ERROR_WINDOW_MS = 60_000
const inputToPaintSamplesMs: number[] = []
let webSocketEventTimes: number[] = []
let webSocketProtocolErrorTimes: number[] = []
let webSocketQueuedOps = 0
const reactCommitSamples: ReactCommitMetric[] = []

function appendBounded<T>(samples: T[], sample: T, maxSamples: number): void {
  samples.push(sample)
  const overflow = samples.length - maxSamples
  if (overflow > 0) samples.splice(0, overflow)
}

export const recordReactCommit: ProfilerOnRenderCallback = (
  id,
  phase,
  actualDuration,
  baseDuration,
  _startTime,
  commitTime
) => {
  if (!import.meta.env.DEV) return
  appendBounded(
    reactCommitSamples,
    {
      id,
      phase,
      actualDurationMs: actualDuration,
      baseDurationMs: baseDuration,
      commitTimeMs: commitTime,
    },
    MAX_REACT_COMMIT_SAMPLES
  )
}

export function getReactPerformanceSnapshot(): ReactPerformanceSnapshot {
  const commits = [...reactCommitSamples]
  return {
    commits,
    slowCommitCount: commits.filter((sample) => sample.actualDurationMs > SLOW_COMMIT_THRESHOLD_MS)
      .length,
    maxActualDurationMs: Math.max(0, ...commits.map((sample) => sample.actualDurationMs)),
  }
}

const monotonicNow = (): number =>
  typeof performance === 'undefined' ? Date.now() : performance.now()

/**
 * Measures one chat input update through the next browser paint. Samples are
 * bounded and intentionally do not notify React subscribers; the dev monitor
 * reads them on its existing low-frequency timer.
 */
export function recordInputToNextPaint(): void {
  if (!import.meta.env.DEV || typeof window === 'undefined') return
  if (document.visibilityState !== 'visible') return
  const startedAt = monotonicNow()
  window.requestAnimationFrame(() => {
    window.setTimeout(() => {
      appendBounded(inputToPaintSamplesMs, monotonicNow() - startedAt, MAX_INPUT_SAMPLES)
    }, 0)
  })
}

export function recordWebSocketEvent(): void {
  if (!import.meta.env.DEV) return
  appendBounded(webSocketEventTimes, monotonicNow(), MAX_WEBSOCKET_EVENT_SAMPLES)
}

export function recordWebSocketProtocolError(): void {
  if (!import.meta.env.DEV) return
  appendBounded(webSocketProtocolErrorTimes, monotonicNow(), MAX_WEBSOCKET_ERROR_SAMPLES)
}

export function adjustWebSocketQueuedOps(delta: number): void {
  if (!import.meta.env.DEV || delta === 0) return
  webSocketQueuedOps = Math.max(0, webSocketQueuedOps + delta)
}

export function getRuntimePerformanceSnapshot(): RuntimePerformanceSnapshot {
  const now = monotonicNow()
  webSocketEventTimes = webSocketEventTimes.filter(
    (sampleTime) => now - sampleTime <= WEBSOCKET_RATE_WINDOW_MS
  )
  webSocketProtocolErrorTimes = webSocketProtocolErrorTimes.filter(
    (sampleTime) => now - sampleTime <= WEBSOCKET_ERROR_WINDOW_MS
  )
  const sortedInputSamples = [...inputToPaintSamplesMs].sort((left, right) => left - right)
  const p95Index = Math.max(0, Math.ceil(sortedInputSamples.length * 0.95) - 1)

  return {
    inputToPaintP95Ms:
      sortedInputSamples.length > 0 ? (sortedInputSamples[p95Index] ?? null) : null,
    webSocketEventsPerSecond: webSocketEventTimes.length / (WEBSOCKET_RATE_WINDOW_MS / 1_000),
    webSocketProtocolErrors60s: webSocketProtocolErrorTimes.length,
    webSocketQueuedOps,
  }
}
