import {
  type ReactPerformanceSnapshot,
  type RuntimePerformanceSnapshot,
  getReactPerformanceSnapshot,
  getRuntimePerformanceSnapshot,
  recordReactCommit,
} from '@/lib/performanceMetrics'
import { cn } from '@/lib/utils'
import type { DesktopPerformanceSnapshot } from '@/types/vestry-desktop'
import { Profiler, type ReactNode, useEffect, useRef, useState } from 'react'

type ChromiumPerformanceMemory = {
  usedJSHeapSize: number
  totalJSHeapSize: number
  jsHeapSizeLimit: number
}

type RendererSample = {
  usedHeapMb: number | null
  totalHeapMb: number | null
  heapDeltaPerMinuteMb: number | null
  longTaskMaxMs: number
  eventLoopLagMs: number
}

type LongTaskSample = {
  startTime: number
  duration: number
}

type HeapSample = {
  sampledAt: number
  usedHeapMb: number
}

const SAMPLE_INTERVAL_MS = 2_000
const LONG_TASK_WINDOW_MS = 10_000
const HEAP_GROWTH_WINDOW_MS = 60_000
const REACT_COMMIT_RATE_WINDOW_MS = 10_000
const toMb = (bytes: number) => bytes / 1024 / 1024
const kbToMb = (kilobytes: number) => kilobytes / 1024
const formatNumber = (value: number | null, digits = 0) =>
  value === null ? '—' : value.toFixed(digits)
const formatSigned = (value: number | null, digits = 1) => {
  if (value === null) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
}

function PerformanceMetric({
  label,
  value,
  attention = false,
  title,
}: {
  label: string
  value: ReactNode
  attention?: boolean
  title?: string
}) {
  return (
    <div
      className="flex shrink-0 items-baseline gap-1.5 border-l border-border/70 px-3 first:border-l-0"
      title={title}
    >
      <dt className="whitespace-nowrap text-[10px] font-normal text-subtle">{label}</dt>
      <dd
        className={cn(
          'whitespace-nowrap text-[11px] font-normal tabular-nums tracking-[-0.01em] text-strong',
          attention && 'text-orange-ink'
        )}
      >
        {value}
      </dd>
    </div>
  )
}

function isMonitorEnabled(): boolean {
  if (!import.meta.env.DEV || typeof window === 'undefined') return false
  const requested = new URLSearchParams(window.location.search).get('perf')
  if (requested === '1') return true
  if (requested === '0') return false
  return window.localStorage.getItem('vestry:perf-monitor') === '1'
}

export function DevProfiler({ id, children }: { id: string; children: ReactNode }) {
  if (!import.meta.env.DEV) return <>{children}</>
  return (
    <Profiler id={id} onRender={recordReactCommit}>
      {children}
    </Profiler>
  )
}

export function PerformanceMonitor() {
  const [enabled, setEnabled] = useState(isMonitorEnabled)
  const longTaskSamplesRef = useRef<LongTaskSample[]>([])
  const heapSamplesRef = useRef<HeapSample[]>([])
  const expectedTickRef = useRef<number | null>(null)
  const [renderer, setRenderer] = useState<RendererSample | null>(null)
  const [desktop, setDesktop] = useState<DesktopPerformanceSnapshot | null>(null)
  const [react, setReact] = useState<ReactPerformanceSnapshot>(getReactPerformanceSnapshot)
  const [runtime, setRuntime] = useState<RuntimePerformanceSnapshot>(getRuntimePerformanceSnapshot)

  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get('perf')
    if (requested === '1') {
      window.localStorage.setItem('vestry:perf-monitor', '1')
    } else if (requested === '0') {
      window.localStorage.removeItem('vestry:perf-monitor')
    }
  }, [])

  useEffect(() => {
    if (!enabled) return
    if (!PerformanceObserver.supportedEntryTypes.includes('longtask')) return
    const observer = new PerformanceObserver((list) => {
      const now = performance.now()
      longTaskSamplesRef.current = [
        ...longTaskSamplesRef.current,
        ...list.getEntries().map((entry) => ({
          startTime: entry.startTime,
          duration: entry.duration,
        })),
      ].filter((sample) => now - sample.startTime <= LONG_TASK_WINDOW_MS)
    })
    observer.observe({ entryTypes: ['longtask'] })
    return () => observer.disconnect()
  }, [enabled])

  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    let sampling = false
    const sample = async () => {
      if (sampling) return
      sampling = true
      const now = performance.now()
      const memory = (performance as Performance & { memory?: ChromiumPerformanceMemory }).memory
      const eventLoopLagMs =
        expectedTickRef.current === null ? 0 : Math.max(0, now - expectedTickRef.current)
      expectedTickRef.current = now + SAMPLE_INTERVAL_MS
      longTaskSamplesRef.current = longTaskSamplesRef.current.filter(
        (sample) => now - sample.startTime <= LONG_TASK_WINDOW_MS
      )
      const usedHeapMb = memory ? toMb(memory.usedJSHeapSize) : null
      if (usedHeapMb !== null) {
        heapSamplesRef.current = [...heapSamplesRef.current, { sampledAt: now, usedHeapMb }].filter(
          (sample) => now - sample.sampledAt <= HEAP_GROWTH_WINDOW_MS
        )
      }
      const firstHeapSample = heapSamplesRef.current[0]
      const lastHeapSample = heapSamplesRef.current.at(-1)
      const heapSampleDuration =
        firstHeapSample && lastHeapSample ? lastHeapSample.sampledAt - firstHeapSample.sampledAt : 0
      const heapDeltaPerMinuteMb =
        firstHeapSample && lastHeapSample && heapSampleDuration >= 5_000
          ? ((lastHeapSample.usedHeapMb - firstHeapSample.usedHeapMb) * 60_000) / heapSampleDuration
          : null
      if (!cancelled) {
        setRenderer({
          usedHeapMb,
          totalHeapMb: memory ? toMb(memory.totalJSHeapSize) : null,
          heapDeltaPerMinuteMb,
          longTaskMaxMs: Math.max(
            0,
            ...longTaskSamplesRef.current.map((sample) => sample.duration)
          ),
          eventLoopLagMs,
        })
        setReact(getReactPerformanceSnapshot())
        setRuntime(getRuntimePerformanceSnapshot())
      }
      try {
        const desktopSnapshot = await window.vestryDesktop?.getPerformanceSnapshot?.()
        if (!cancelled && desktopSnapshot) setDesktop(desktopSnapshot)
      } catch {
        if (!cancelled) setDesktop(null)
      } finally {
        sampling = false
      }
    }
    void sample()
    const intervalId = window.setInterval(() => void sample(), SAMPLE_INTERVAL_MS)
    return () => {
      cancelled = true
      expectedTickRef.current = null
      window.clearInterval(intervalId)
    }
  }, [enabled])

  if (!enabled) return null

  const rendererProcess = desktop?.processes.find((process) => process.type === 'Tab')
  const rendererCpu = rendererProcess?.cpuPercent ?? null
  const appMemoryMb = desktop
    ? desktop.processes.reduce((total, process) => total + kbToMb(process.workingSetSizeKb), 0)
    : null
  const processMemoryBreakdown = desktop?.processes
    .map((process) => `${process.type}: ${kbToMb(process.workingSetSizeKb).toFixed(0)} mb`)
    .join(' · ')
  const heapDeltaPerMinute = renderer?.heapDeltaPerMinuteMb ?? null
  const eventLoopLag = renderer?.eventLoopLagMs ?? null
  const longTaskMax = renderer?.longTaskMaxMs ?? 0
  const now = performance.now()
  const commitsPerSecond =
    react.commits.filter((commit) => now - commit.commitTimeMs <= REACT_COMMIT_RATE_WINDOW_MS)
      .length /
    (REACT_COMMIT_RATE_WINDOW_MS / 1_000)
  const inputP95 = runtime.inputToPaintP95Ms
  const webSocketNeedsAttention =
    runtime.webSocketQueuedOps > 0 || runtime.webSocketProtocolErrors60s > 0
  const needsAttention =
    (rendererCpu ?? 0) >= 80 ||
    (appMemoryMb ?? 0) >= 1_024 ||
    (heapDeltaPerMinute ?? 0) >= 10 ||
    (inputP95 ?? 0) >= 50 ||
    longTaskMax >= 50 ||
    (eventLoopLag ?? 0) >= 50 ||
    commitsPerSecond >= 20 ||
    webSocketNeedsAttention

  return (
    <aside
      aria-label="Development performance monitor"
      className="electron-no-drag mt-1 flex h-8 w-full shrink-0 items-center overflow-hidden rounded-[9px] border border-border/80 bg-background/80 shadow-[0_1px_2px_rgba(0,0,0,calc(0.025*var(--shadow-strength)))] backdrop-blur-xl"
    >
      <div className="flex shrink-0 items-center gap-2 px-3">
        <span
          className={cn(
            'size-1.5 rounded-full',
            needsAttention ? 'bg-orange-500' : 'bg-emerald-500'
          )}
          aria-hidden
        />
        <span className="whitespace-nowrap text-[10px] font-normal text-secondary-text">
          Local performance
        </span>
        <span className="text-[9px] tabular-nums text-disabled">2s</span>
      </div>

      <dl className="scrollbar-hide flex min-w-0 flex-1 items-center overflow-x-auto">
        <PerformanceMetric
          label="Cpu"
          value={`${formatNumber(rendererCpu, 1)}%`}
          attention={(rendererCpu ?? 0) >= 80}
        />
        <PerformanceMetric
          label="App memory"
          value={`${formatNumber(appMemoryMb)} mb`}
          attention={(appMemoryMb ?? 0) >= 1_024}
          title={processMemoryBreakdown}
        />
        <PerformanceMetric
          label="Heap"
          value={`${formatNumber(renderer?.usedHeapMb ?? null)} mb · ${formatSigned(
            heapDeltaPerMinute
          )}/min`}
          attention={(heapDeltaPerMinute ?? 0) >= 10}
          title={`Allocated heap: ${formatNumber(renderer?.totalHeapMb ?? null)} mb`}
        />
        <PerformanceMetric
          label="Input p95"
          value={`${formatNumber(inputP95, 1)} ms`}
          attention={(inputP95 ?? 0) >= 50}
        />
        <PerformanceMetric
          label="Long task max"
          value={`${formatNumber(longTaskMax, 1)} ms`}
          attention={longTaskMax >= 50}
        />
        <PerformanceMetric
          label="Event-loop lag"
          value={`${formatNumber(eventLoopLag, 1)} ms`}
          attention={(eventLoopLag ?? 0) >= 50}
        />
        <PerformanceMetric
          label="Commits/s"
          value={formatNumber(commitsPerSecond, 1)}
          attention={commitsPerSecond >= 20}
          title={`Slow commits: ${react.slowCommitCount} · Max render: ${formatNumber(
            react.maxActualDurationMs,
            1
          )} ms`}
        />
        <PerformanceMetric
          label="Ws events"
          value={`${formatNumber(runtime.webSocketEventsPerSecond, 1)}/s · ${
            runtime.webSocketQueuedOps
          } queued`}
          attention={runtime.webSocketQueuedOps > 0}
        />
        <PerformanceMetric
          label="Ws errors"
          value={runtime.webSocketProtocolErrors60s}
          attention={runtime.webSocketProtocolErrors60s > 0}
          title="Protocol validation errors in the last 60 seconds"
        />
      </dl>

      <button
        type="button"
        aria-label="Close performance monitor"
        className="flex h-full w-8 shrink-0 items-center justify-center text-[14px] text-disabled transition-colors hover:bg-surface-soft hover:text-secondary-text"
        onClick={() => {
          window.localStorage.removeItem('vestry:perf-monitor')
          setEnabled(false)
        }}
      >
        ×
      </button>
    </aside>
  )
}
