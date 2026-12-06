import {
  type ReactNode,
  type RefCallback,
  memo,
  useCallback,
  useLayoutEffect,
  useSyncExternalStore,
} from 'react'
import { flushSync } from 'react-dom'

export type ChatVirtualEntry = {
  id: number
  turnId: number
  retained?: boolean
  estimatedHeight?: number
}

type WindowCell = {
  entry: ChatVirtualEntry
  index: number
  offset: number
  height: number
}
type WindowSnapshot = {
  cells: readonly WindowCell[]
  totalHeight: number
}
const EMPTY_WINDOW: WindowSnapshot = { cells: [], totalHeight: 0 }
const OVERSCAN = 2

/** First cell whose bottom is below the viewport's top. */
export function transcriptRange(
  offsets: readonly number[],
  heights: readonly number[],
  top: number,
  height: number
): { start: number; end: number } {
  let low = 0
  let high = offsets.length
  while (low < high) {
    const middle = (low + high) >>> 1
    if (offsets[middle] + heights[middle] <= top) low = middle + 1
    else high = middle
  }
  const start = Math.min(low, Math.max(0, offsets.length - 1))
  low = start
  high = offsets.length
  while (low < high) {
    const middle = (low + high) >>> 1
    if (offsets[middle] < top + height) low = middle + 1
    else high = middle
  }
  return { start, end: Math.min(offsets.length, Math.max(start + 1, low)) }
}

/**
 * Codex's measured-offset window: retain geometry for history, DOM only for
 * the visible range and explicit interactions. Scroll work visits mounted cells.
 */
export class ChatTranscriptViewport {
  private scroll: HTMLDivElement | null = null
  private content: HTMLDivElement | null = null
  private entries: readonly ChatVirtualEntry[] = []
  private indexById = new Map<number, number>()
  private retainedIndices: number[] = []
  private rows = new Map<number, HTMLDivElement>()
  private cells = new Map<number, HTMLDivElement>()
  private measuredHeights = new Map<number, number>()
  private listeners = new Set<() => void>()
  private observer: ResizeObserver | null = null
  private frame: number | null = null
  // Geometry belongs to the viewport. React receives immutable mounted cells,
  // so updating a trailing height need not copy all historical offsets.
  private offsets: number[] = []
  private heights: number[] = []
  private totalHeight = 0
  private snapshot: WindowSnapshot = EMPTY_WINDOW
  private visibleTurns: ReadonlySet<number> = new Set()
  private anchor: { id: number; contentTop: number } | null = null
  private revealedId: number | null = null
  private scrollWidth = 0
  private contentOffset = 0

  private readonly onHistoryOffsetChange: (scroll: HTMLElement, delta: number) => void

  constructor(
    onHistoryOffsetChange = (scroll: HTMLElement, delta: number) => {
      scroll.scrollTop += delta
    }
  ) {
    this.onHistoryOffsetChange = onHistoryOffsetChange
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  getWindow = () => this.snapshot
  getVisibleTurns = () => this.visibleTurns
  private publish() {
    for (const listener of this.listeners) listener()
  }

  attach = (scroll: HTMLDivElement | null) => {
    if (scroll === this.scroll) return
    this.observer?.disconnect()
    this.scroll?.removeEventListener('scroll', this.onScroll)
    this.scroll?.removeEventListener('focusout', this.onInteractionChange)
    document.removeEventListener('selectionchange', this.onInteractionChange)
    if (this.frame !== null) cancelAnimationFrame(this.frame)
    this.frame = null
    this.anchor = null
    this.scroll = scroll
    if (!scroll) return
    this.scrollWidth = scroll.clientWidth
    this.observer = new ResizeObserver((records) => {
      let changedFrom = Number.POSITIVE_INFINITY
      for (const record of records) {
        if (record.target === this.scroll) {
          if (this.scrollWidth !== scroll.clientWidth) {
            this.scrollWidth = scroll.clientWidth
            this.measuredHeights.clear()
            changedFrom = 0
          }
          continue
        }
        const id = Number((record.target as HTMLElement).dataset.chatLayoutId)
        const index = this.indexById.get(id)
        if (index === undefined) continue
        const height = record.borderBoxSize?.[0]?.blockSize ?? record.contentRect.height
        if (height > 0 && this.measuredHeights.get(id) !== height) {
          this.measuredHeights.set(id, height)
          changedFrom = Math.min(changedFrom, index)
        }
      }
      if (changedFrom !== Number.POSITIVE_INFINITY) {
        this.captureAnchor()
        this.rebuildLayout(changedFrom)
      } else this.refreshWindow()
    })
    this.observer.observe(scroll)
    for (const node of this.cells.values()) this.observer.observe(node)
    scroll.addEventListener('scroll', this.onScroll, { passive: true })
    scroll.addEventListener('focusout', this.onInteractionChange)
    document.addEventListener('selectionchange', this.onInteractionChange)
    this.refreshWindow()
  }

  attachContent = (node: HTMLDivElement | null) => {
    this.content = node
    this.contentOffset = this.contentTop()
    this.refreshWindow()
  }

  setEntries = (entries: readonly ChatVirtualEntry[]) => {
    if (entries === this.entries) return
    this.captureAnchor()
    this.entries = entries
    this.indexById = new Map(entries.map((entry, index) => [entry.id, index]))
    this.retainedIndices = []
    for (const [index, entry] of entries.entries()) {
      if (entry.retained) this.retainedIndices.push(index)
    }
    for (const id of this.measuredHeights.keys()) {
      if (!this.indexById.has(id)) this.measuredHeights.delete(id)
    }
    this.rebuildLayout()
  }

  private rebuildLayout(from = 0) {
    let totalHeight = from > 0 ? this.offsets[from - 1] + this.heights[from - 1] : 0
    this.offsets.length = this.entries.length
    this.heights.length = this.entries.length
    for (let index = from; index < this.entries.length; index++) {
      const entry = this.entries[index]
      this.offsets[index] = totalHeight
      const height = this.measuredHeights.get(entry.id) ?? entry.estimatedHeight ?? 240
      this.heights[index] = height
      totalHeight += height
    }
    this.totalHeight = totalHeight
    this.refreshWindow(true)
  }

  private contentTop() {
    if (!this.scroll || !this.content) return 0
    return (
      this.content.getBoundingClientRect().top -
      this.scroll.getBoundingClientRect().top +
      this.scroll.scrollTop
    )
  }
  private range() {
    return transcriptRange(
      this.offsets,
      this.heights,
      Math.max(0, (this.scroll?.scrollTop ?? 0) - this.contentTop()),
      this.scroll?.clientHeight ?? 800
    )
  }
  private onScroll = () => {
    const { start, end } = this.range()
    // Navigation retention lasts until scrolling reaches the destination.
    if (this.revealedId !== null) {
      const index = this.indexById.get(this.revealedId)
      if (index === undefined || (index >= start && index < end)) this.revealedId = null
    }
    for (let index = start; index < end; index++) {
      if (!this.cells.has(this.entries[index].id)) {
        this.refreshWindow()
        return
      }
    }
    this.scheduleRefresh()
  }
  private onInteractionChange = () => {
    this.scheduleRefresh()
  }
  private scheduleRefresh() {
    if (this.frame !== null) return
    this.frame = requestAnimationFrame(() => {
      this.frame = null
      this.refreshWindow()
    })
  }
  private refreshWindow(force = false) {
    const { start, end } = this.range()
    const indices = new Set(this.retainedIndices)
    for (
      let index = Math.max(0, start - OVERSCAN);
      index < Math.min(this.entries.length, end + OVERSCAN);
      index++
    ) {
      indices.add(index)
    }
    const selection = window.getSelection()
    const selectedRange =
      selection && !selection.isCollapsed && selection.rangeCount > 0
        ? selection.getRangeAt(0)
        : null
    // These are only the currently mounted rows, not the entire transcript.
    for (const [id, node] of this.rows) {
      if (
        node.contains(document.activeElement) ||
        node.querySelector('[data-state="open"], [aria-expanded="true"]') ||
        selectedRange?.intersectsNode(node)
      ) {
        const index = this.indexById.get(id)
        if (index !== undefined) indices.add(index)
      }
    }
    if (this.revealedId !== null) {
      const index = this.indexById.get(this.revealedId)
      if (index !== undefined) indices.add(index)
    }
    const next = [...indices].sort((a, b) => a - b)
    const visibleTurns = new Set<number>()
    for (let index = start; index < end; index++) {
      if (this.entries[index]) visibleTurns.add(this.entries[index].turnId)
    }
    const visibilityChanged =
      visibleTurns.size !== this.visibleTurns.size ||
      [...visibleTurns].some((id) => !this.visibleTurns.has(id))
    if (visibilityChanged) this.visibleTurns = visibleTurns
    if (
      force ||
      next.length !== this.snapshot.cells.length ||
      next.some((index, position) => index !== this.snapshot.cells[position].index)
    ) {
      this.snapshot = {
        totalHeight: this.totalHeight,
        cells: next.map((index) => ({
          entry: this.entries[index],
          index,
          offset: this.offsets[index],
          height: this.heights[index],
        })),
      }
      this.publish()
    } else if (visibilityChanged) this.publish()
  }

  register = (id: number, _turnId: number, node: HTMLDivElement | null) => {
    if (node) this.rows.set(id, node)
    else this.rows.delete(id)
  }
  registerCell = (id: number, node: HTMLDivElement | null) => {
    const previous = this.cells.get(id)
    if (previous) this.observer?.unobserve(previous)
    if (node) {
      this.cells.set(id, node)
      this.observer?.observe(node)
    } else this.cells.delete(id)
  }

  /** Preserve the first visible message when loading older history or measuring. */
  captureAnchor = () => {
    if (this.anchor || !this.entries.length || !this.scroll) return
    const { start } = transcriptRange(
      this.offsets,
      this.heights,
      Math.max(0, this.scroll.scrollTop - this.contentOffset),
      this.scroll.clientHeight
    )
    const entry = this.entries[start]
    if (entry)
      this.anchor = {
        id: entry.id,
        contentTop: this.contentOffset + this.offsets[start],
      }
  }
  restoreAnchor = (committed: WindowSnapshot = this.snapshot) => {
    if (committed !== this.snapshot) return
    const anchor = this.anchor
    this.anchor = null
    this.contentOffset = this.contentTop()
    if (!anchor || !this.scroll) return
    const index = this.indexById.get(anchor.id)
    if (index === undefined) return
    // Report only layout movement above the row. Input may have changed scrollTop
    // since capture, even when this measurement changed nothing above the reader.
    const delta = this.contentOffset + this.offsets[index] - anchor.contentTop
    if (Math.abs(delta) > 0.5) this.onHistoryOffsetChange(this.scroll, delta)
    this.refreshWindow()
  }

  /** Mount a navigation target even when it has never entered the viewport. */
  reveal = (messageId: number) => {
    if (!this.indexById.has(messageId)) return null
    const mounted = this.rows.get(messageId)
    if (mounted) return mounted
    flushSync(() => {
      this.revealedId = messageId
      this.refreshWindow()
    })
    return this.rows.get(messageId) ?? null
  }
}

const VirtualCell = memo(function VirtualCell({
  viewport,
  id,
  children,
}: {
  viewport: ChatTranscriptViewport
  id: number
  children: ReactNode
}) {
  const attach = useCallback(
    (node: HTMLDivElement | null) => viewport.registerCell(id, node),
    [id, viewport]
  )
  // flow-root includes the existing row's top margin in measured cell height.
  return (
    <div ref={attach} data-chat-layout-id={id} style={{ display: 'flow-root' }}>
      {children}
    </div>
  )
})

export function ChatVirtualTranscript({
  viewport,
  entries,
  renderRow,
}: {
  viewport: ChatTranscriptViewport
  entries: readonly ChatVirtualEntry[]
  renderRow: (entry: ChatVirtualEntry, index: number) => ReactNode
}) {
  const snapshot = useSyncExternalStore(viewport.subscribe, viewport.getWindow, viewport.getWindow)
  useLayoutEffect(() => viewport.setEntries(entries), [entries, viewport])
  useLayoutEffect(() => viewport.restoreAnchor(snapshot), [snapshot, viewport])
  const children: ReactNode[] = []
  let previousBottom = 0
  for (const { entry, index, offset: top, height } of snapshot.cells) {
    if (top > previousBottom) {
      children.push(
        <div key={`gap-${entry.id}`} aria-hidden style={{ height: top - previousBottom }} />
      )
    }
    children.push(
      <VirtualCell key={entry.id} viewport={viewport} id={entry.id}>
        {renderRow(entry, index)}
      </VirtualCell>
    )
    previousBottom = top + height
  }
  if (snapshot.totalHeight > previousBottom) {
    children.push(
      <div key="tail-gap" aria-hidden style={{ height: snapshot.totalHeight - previousBottom }} />
    )
  }
  return <div ref={viewport.attachContent}>{children}</div>
}

export const ChatViewportRow = memo(function ChatViewportRow({
  viewport,
  messageId,
  turnId,
  role,
  className,
  activeRef,
  children,
}: {
  viewport: ChatTranscriptViewport
  messageId: number
  turnId: number
  role: string
  className?: string
  retained: boolean
  activeRef?: RefCallback<HTMLDivElement>
  children: ReactNode
}) {
  const attach = useCallback(
    (node: HTMLDivElement | null) => {
      viewport.register(messageId, turnId, node)
    },
    [messageId, turnId, viewport]
  )
  const attachBody = useCallback(
    (node: HTMLDivElement | null) => {
      activeRef?.(node)
    },
    [activeRef]
  )
  return (
    <div
      ref={attach}
      data-chat-message-role={role}
      data-chat-message-id={messageId}
      data-chat-turn-id={turnId}
      className={className}
    >
      <div ref={attachBody}>{children}</div>
    </div>
  )
})
