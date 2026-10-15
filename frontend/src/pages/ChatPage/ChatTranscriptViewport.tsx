import {
  Activity, type ReactNode, type RefCallback, memo, useCallback,
  useLayoutEffect, useRef, useSyncExternalStore,
} from 'react'
import { flushSync } from 'react-dom'

type Row = {
  node: HTMLDivElement
  turnId: number
  near: boolean
  visible: boolean
  height: number
}

/** One viewport owns row observation, turn retention and navigation geometry. */
export class ChatTranscriptViewport {
  private scroll: HTMLDivElement | null = null
  private rows = new Map<number, Row>()
  private listeners = new Set<() => void>()
  private rangeObserver: IntersectionObserver | null = null
  private visibleObserver: IntersectionObserver | null = null
  private resizeObserver: ResizeObserver | null = null
  private nearTurns = new Set<number>()
  private visibleTurns: ReadonlySet<number> = new Set()
  private retainedTurns = new Set<number>()
  private heightChanges = new Map<number, number>()
  private resizeFrame: number | null = null
  private anchor: { node: HTMLElement; top: number } | null = null

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }
  isNear = (turnId: number) => this.nearTurns.has(turnId) || this.retainedTurns.has(turnId)
  getVisibleTurns = () => this.visibleTurns
  private publish() { for (const listener of this.listeners) listener() }

  attach = (scroll: HTMLDivElement | null) => {
    if (scroll === this.scroll) return
    this.rangeObserver?.disconnect()
    this.visibleObserver?.disconnect()
    this.resizeObserver?.disconnect()
    this.scroll?.removeEventListener('focusout', this.releaseFocus)
    if (this.resizeFrame !== null) cancelAnimationFrame(this.resizeFrame)
    this.resizeFrame = null
    this.heightChanges.clear()
    this.scroll = scroll
    if (!scroll) return
    this.rangeObserver = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const row = this.rows.get(Number((entry.target as HTMLElement).dataset.chatMessageId))
        if (row) row.near = entry.isIntersecting
      }
      this.refreshRange()
    }, { root: scroll, rootMargin: '1000px 0px' })
    this.visibleObserver = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const row = this.rows.get(Number((entry.target as HTMLElement).dataset.chatMessageId))
        if (row) row.visible = entry.isIntersecting
      }
      const next = new Set([...this.rows.values()].filter((row) => row.visible).map((row) => row.turnId))
      if (next.size !== this.visibleTurns.size || [...next].some((id) => !this.visibleTurns.has(id))) {
        this.visibleTurns = next
        this.publish()
      }
    }, { root: scroll, rootMargin: '-16px 0px 0px' })
    this.resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const node = entry.target as HTMLElement
        const id = Number(node.parentElement?.dataset.chatMessageId)
        const height = entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height
        if (height > 0) this.heightChanges.set(id, height)
      }
      if (this.resizeFrame !== null) return
      this.resizeFrame = requestAnimationFrame(() => {
        this.resizeFrame = null
        for (const [id, height] of this.heightChanges) {
          const row = this.rows.get(id)
          if (row) row.height = height
        }
        this.heightChanges.clear()
      })
    })
    scroll.addEventListener('focusout', this.releaseFocus)
    for (const row of this.rows.values()) this.observe(row)
  }

  private observe(row: Row) {
    this.rangeObserver?.observe(row.node)
    this.visibleObserver?.observe(row.node)
    const body = row.node.firstElementChild
    if (body) this.resizeObserver?.observe(body)
  }
  register = (id: number, turnId: number, node: HTMLDivElement | null) => {
    const previous = this.rows.get(id)
    if (previous) {
      this.rangeObserver?.unobserve(previous.node)
      this.visibleObserver?.unobserve(previous.node)
      if (previous.node.firstElementChild) this.resizeObserver?.unobserve(previous.node.firstElementChild)
    }
    if (!node) { this.rows.delete(id); return }
    const row = { node, turnId, near: previous?.near ?? false, visible: previous?.visible ?? false, height: previous?.height ?? 240 }
    this.rows.set(id, row)
    this.observe(row)
  }
  observeBody = (id: number) => {
    const row = this.rows.get(id)
    if (row) this.observe(row)
  }
  getHeight = (id: number) => this.rows.get(id)?.height ?? 240
  rememberHeight = (id: number, height: number) => {
    const row = this.rows.get(id)
    if (row && height > 0) row.height = height
  }
  retainFocus = (turnId: number) => {
    this.retainedTurns.add(turnId)
  }
  private releaseFocus = () => {
    // Focus can move into a portal; an open control still belongs to its turn.
    queueMicrotask(() => this.refreshRange())
  }
  private refreshRange() {
    const next = new Set([...this.rows.values()].filter((row) => row.near).map((row) => row.turnId))
    const protectedTurns = new Set<number>()
    const selection = window.getSelection()
    const selectionRange = selection && !selection.isCollapsed && selection.rangeCount > 0
      ? selection.getRangeAt(0) : null
    for (const row of this.rows.values()) {
      if (row.node.contains(document.activeElement) || row.node.querySelector('[data-state="open"], [aria-expanded="true"]:focus') || selectionRange?.intersectsNode(row.node)) {
        next.add(row.turnId)
        protectedTurns.add(row.turnId)
      }
    }
    this.retainedTurns = protectedTurns
    if (next.size === this.nearTurns.size && [...next].every((id) => this.nearTurns.has(id))) return
    this.captureAnchor()
    this.nearTurns = next
    this.publish()
  }

  private captureAnchor() {
    if (this.anchor) return
    const row = [...this.rows.values()].find((row) => row.visible && row.node.firstElementChild?.getBoundingClientRect().height)
    if (row) this.anchor = { node: row.node, top: row.node.getBoundingClientRect().top }
  }
  restoreAnchor = () => {
    const anchor = this.anchor
    this.anchor = null
    if (!anchor?.node.isConnected || !this.scroll) return
    const delta = anchor.node.getBoundingClientRect().top - anchor.top
    if (Math.abs(delta) > 0.5) this.scroll.scrollTop += delta
  }

  /** Materialize the target before the existing smooth/instant navigation runs. */
  reveal = (messageId: number) => {
    const row = this.rows.get(messageId)
    if (!row) return null
    if (this.isNear(row.turnId)) return row.node
    this.captureAnchor()
    flushSync(() => {
      this.nearTurns = new Set([...this.nearTurns, row.turnId])
      this.publish()
    })
    return row.node
  }
}

export const ChatViewportRow = memo(function ChatViewportRow({
  viewport, messageId, turnId, role, className, retained, activeRef, children,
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
  const read = useCallback(() => retained || viewport.isNear(turnId), [retained, turnId, viewport])
  const visible = useSyncExternalStore(viewport.subscribe, read, read)
  const body = useRef<HTMLDivElement | null>(null)
  const visited = useRef(false)
  const content = useRef(children)
  if (visible) { visited.current = true; content.current = children }
  const attach = useCallback((node: HTMLDivElement | null) => {
    viewport.register(messageId, turnId, node)
  }, [messageId, turnId, viewport])
  const attachBody = useCallback((node: HTMLDivElement | null) => {
    body.current = node
    activeRef?.(node)
    viewport.observeBody(messageId)
  }, [activeRef, messageId, viewport])
  useLayoutEffect(() => {
    viewport.restoreAnchor()
    if (!visible || !body.current) return
    viewport.rememberHeight(messageId, body.current.getBoundingClientRect().height)
    viewport.observeBody(messageId)
    return () => {
      // ResizeObserver owns live heights; do not measure Activity's hidden DOM.
      if (body.current && body.current.getBoundingClientRect().height > 0) {
        viewport.rememberHeight(messageId, body.current.getBoundingClientRect().height)
      }
    }
  }, [messageId, viewport, visible])
  return (
    <div ref={attach} data-chat-message-role={role} data-chat-message-id={messageId}
      data-chat-turn-id={turnId} className={className}
      style={visible ? undefined : { height: viewport.getHeight(messageId) }}
      onFocusCapture={() => viewport.retainFocus(turnId)}>
      {visited.current && (
        <Activity mode={visible ? 'visible' : 'hidden'}>
          <div ref={attachBody}>{content.current}</div>
        </Activity>
      )}
    </div>
  )
})
