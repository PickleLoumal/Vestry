import * as Tooltip from '@radix-ui/react-tooltip'
import { useReducedMotion } from 'framer-motion'
import { type PointerEvent, type RefObject, useEffect, useMemo, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ChatMessage } from './types'
import './chat-navigation-rail.css'

// Geometry and interaction recovered from Codex 26.1007.21159's ASAR.
// See artifacts/codex-chat-navigation-20261010/evidence.md for source ownership.
interface NavigationItem {
  id: number
  label: string
  response: string
}

function messageLabel(message: ChatMessage): string {
  return (
    message.content.trim() ||
    message.files?.map((file) => file.filename).join(', ') ||
    (message.images?.length ? 'Image attachment' : '(No content)')
  )
}

export function chatNavigationItems(messages: ChatMessage[]): NavigationItem[] {
  const items: NavigationItem[] = []
  for (const message of messages) {
    if (message.role === 'user') {
      items.push({ id: message.id, label: messageLabel(message), response: '' })
      continue
    }
    const item = items.at(-1)
    if (message.role !== 'strategist' || !item) continue
    // The verified document is the answer authority; reasoning/tool results are not previews.
    const text = message.document?.plain_text ?? message.content
    if (text.trim()) item.response = [item.response, text].filter(Boolean).join('\n')
  }
  return items
}

interface ChatNavigationRailProps {
  messages: ChatMessage[]
  scrollContainerRef: RefObject<HTMLDivElement | null>
  onNavigate: () => void
}

export function ChatNavigationRail(props: ChatNavigationRailProps) {
  const items = useMemo(() => chatNavigationItems(props.messages), [props.messages])
  return items.length < 4 ? null : <NavigationRail {...props} items={items} />
}

function NavigationRail({
  items,
  scrollContainerRef,
  onNavigate,
}: ChatNavigationRailProps & { items: NavigationItem[] }) {
  const reducedMotion = useReducedMotion()
  const [visible, setVisible] = useState(false)
  const [activeIds, setActiveIds] = useState<Set<number>>(
    () => new Set([items[items.length - 1].id])
  )
  const [hoveredId, setHoveredId] = useState<number | null>(null)
  const [previewId, setPreviewId] = useState<number | null>(null)
  const [scrubbedId, setScrubbedId] = useState<number | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const pointerInside = useRef(false)
  const suppressClick = useRef(false)
  const drag = useRef<{ id: number; pointerId: number; button: HTMLButtonElement } | null>(null)
  const clickResetTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const itemIdsKey = items.map((item) => item.id).join(',')

  useEffect(() => {
    const scroll = scrollContainerRef.current
    const content = scroll?.querySelector<HTMLElement>('[data-chat-navigation-content]')
    if (!scroll || !content) return
    const measure = () => {
      const viewport = scroll.getBoundingClientRect()
      const scale = scroll.offsetWidth > 0 ? viewport.width / scroll.offsetWidth : 1
      setVisible(
        (content.getBoundingClientRect().left - viewport.left) / (scale > 0 ? scale : 1) >= 48
      )
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(scroll)
    observer.observe(content)
    window.addEventListener('resize', measure)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [scrollContainerRef])

  useEffect(() => {
    const scroll = scrollContainerRef.current
    if (!scroll) return
    const intersections = new Set<Element>()
    const turnIds = itemIdsKey.split(',').map(Number)
    const publish = () => {
      const visibleIds = new Set(
        [...intersections].map((node) => Number((node as HTMLElement).dataset.chatTurnId))
      )
      const first = turnIds.findIndex((id) => visibleIds.has(id))
      if (first < 0) return
      const last = turnIds.findLastIndex((id) => visibleIds.has(id))
      const next = new Set(turnIds.slice(first, last + 1))
      setActiveIds((previous) =>
        previous.size === next.size && [...previous].every((id) => next.has(id)) ? previous : next
      )
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) intersections.add(entry.target)
          else intersections.delete(entry.target)
        }
        publish()
      },
      { root: scroll, rootMargin: '-16px 0px 0px 0px' }
    )
    const observed = new Set<Element>()
    const reconcile = () => {
      const nodes = new Set(scroll.querySelectorAll('[data-chat-turn-id]'))
      for (const node of nodes) {
        if (!observed.has(node)) {
          observed.add(node)
          observer.observe(node)
        }
      }
      for (const node of observed) {
        if (!nodes.has(node)) {
          observed.delete(node)
          intersections.delete(node)
          observer.unobserve(node)
        }
      }
      publish()
    }
    const mutations = new MutationObserver(reconcile)
    mutations.observe(scroll, { childList: true, subtree: true })
    reconcile()
    return () => {
      mutations.disconnect()
      observer.disconnect()
    }
  }, [itemIdsKey, scrollContainerRef])

  useEffect(() => {
    if (!visible || hoveredId !== null || scrubbedId !== null) return
    const list = listRef.current
    const button = list?.querySelector<HTMLElement>(`[data-navigation-item="${[...activeIds][0]}"]`)
    if (!list || !button) return
    // Scroll only the rail, never scrollIntoView (which would also move the transcript).
    const top =
      button.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop
    if (top < list.scrollTop) list.scrollTop = top
    else if (top + button.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = top + button.offsetHeight - list.clientHeight + 1
    }
  }, [activeIds, visible, hoveredId, scrubbedId])

  useEffect(() => () => clearTimeout(clickResetTimer.current), [])

  const navigate = (id: number, instant = false) => {
    const scroll = scrollContainerRef.current
    const target = scroll?.querySelector<HTMLElement>(`[data-chat-message-id="${id}"]`)
    if (!scroll || !target) return
    onNavigate()
    scroll.scrollTo({
      top:
        scroll.scrollTop + target.getBoundingClientRect().top - scroll.getBoundingClientRect().top,
      behavior: instant || reducedMotion ? 'instant' : 'smooth',
    })
    const bubble = target.querySelector<HTMLElement>('[data-user-message-bubble]')
    bubble?.animate?.(
      [
        { backgroundColor: 'color-mix(in srgb, var(--foreground) 14%, transparent)' },
        { backgroundColor: 'color-mix(in srgb, var(--foreground) 14%, transparent)', offset: 0.35 },
        { backgroundColor: 'color-mix(in srgb, var(--foreground) 5%, transparent)' },
      ],
      { duration: reducedMotion ? 0 : 1400, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' }
    )
  }

  const itemButton = (target: EventTarget | null) => {
    const button =
      target instanceof Element ? target.closest<HTMLButtonElement>('[data-navigation-item]') : null
    return button && listRef.current?.contains(button) ? button : null
  }
  const release = (event: PointerEvent) => {
    const current = drag.current
    if (!current || current.pointerId !== event.pointerId) return
    drag.current = null
    setScrubbedId(null)
    setHoveredId(pointerInside.current ? current.id : null)
    if (current.button.hasPointerCapture?.(event.pointerId))
      current.button.releasePointerCapture(event.pointerId)
    if (!pointerInside.current) setPreviewId(null)
    clearTimeout(clickResetTimer.current)
    clickResetTimer.current = setTimeout(() => {
      suppressClick.current = false
    }, 0)
  }
  const startDrag = (event: PointerEvent) => {
    if (event.button !== 0) return
    const button = itemButton(event.target)
    if (!button) return
    const id = Number(button.dataset.navigationItem)
    suppressClick.current = false
    pointerInside.current = true
    drag.current = { id, pointerId: event.pointerId, button }
    setScrubbedId(id)
    setPreviewId(id)
    button.setPointerCapture?.(event.pointerId)
  }
  const move = (event: PointerEvent) => {
    const current = drag.current
    if (!current || current.pointerId !== event.pointerId) return
    if (!(event.buttons & 1)) return release(event)
    const bounds = event.currentTarget.getBoundingClientRect()
    const button = itemButton(
      document.elementFromPoint(
        bounds.left + bounds.width / 2,
        Math.min(bounds.bottom - 1, Math.max(bounds.top, event.clientY))
      )
    )
    if (!button) return
    const id = Number(button.dataset.navigationItem)
    if (id === current.id) return
    current.id = id
    suppressClick.current = true
    setScrubbedId(id)
    setPreviewId(id)
    navigate(id, true)
  }
  const highlightedIndex = items.findIndex((item) => item.id === (scrubbedId ?? hoveredId))
  const groups = Array.from({ length: Math.ceil(items.length / 64) }, (_, index) =>
    items.slice(index * 64, (index + 1) * 64)
  )

  if (!visible) return null
  return (
    <Tooltip.Provider delayDuration={200}>
      <nav aria-label="User messages" className="chat-navigation-rail">
        <div
          ref={listRef}
          data-floating-navigation-rail-list
          data-scrubbing={scrubbedId !== null || undefined}
          className="chat-navigation-list"
          onPointerDownCapture={startDrag}
          onPointerMove={move}
          onPointerUpCapture={release}
          onPointerCancelCapture={release}
          onLostPointerCapture={release}
          onPointerEnter={() => {
            pointerInside.current = true
          }}
          onPointerLeave={() => {
            pointerInside.current = false
            setHoveredId(null)
            if (!drag.current) setPreviewId(null)
          }}
        >
          <div className="chat-navigation-groups">
            {groups.map((group, groupIndex) => (
              <div
                key={group[0].id}
                className="chat-navigation-group"
                style={{ height: group.length * 10 }}
              >
                {group.map((item, localIndex) => {
                  const index = groupIndex * 64 + localIndex
                  const distance =
                    highlightedIndex < 0 ? undefined : Math.abs(index - highlightedIndex)
                  return (
                    <Tooltip.Root
                      key={item.id}
                      open={previewId === item.id}
                      onOpenChange={(open) => {
                        if (open) setPreviewId(item.id)
                        else if (!drag.current)
                          setPreviewId((current) => (current === item.id ? null : current))
                      }}
                    >
                      <Tooltip.Trigger asChild>
                        <button
                          type="button"
                          data-navigation-item={item.id}
                          data-scrub-target={scrubbedId === item.id || undefined}
                          aria-current={activeIds.has(item.id) ? 'true' : undefined}
                          aria-label={`Jump to user message ${index + 1}`}
                          className="chat-navigation-button"
                          onPointerEnter={() => setHoveredId(item.id)}
                          onFocus={() => {
                            setHoveredId(item.id)
                            setPreviewId(item.id)
                          }}
                          onBlur={() => {
                            setHoveredId(null)
                            if (!drag.current) setPreviewId(null)
                          }}
                          onClick={() => {
                            if (!suppressClick.current) {
                              setPreviewId(item.id)
                              navigate(item.id)
                            }
                          }}
                        >
                          <span className="chat-navigation-marker-wrapper">
                            <span
                              className="chat-navigation-marker"
                              data-neighbor-distance={distance}
                            >
                              <span className="chat-navigation-marker-line" />
                            </span>
                          </span>
                        </button>
                      </Tooltip.Trigger>
                      <Tooltip.Portal>
                        <Tooltip.Content
                          side="right"
                          sideOffset={0}
                          align="center"
                          collisionPadding={8}
                          className="chat-navigation-preview"
                        >
                          <div className="chat-navigation-preview-title">{item.label}</div>
                          {item.response ? (
                            <div className="chat-navigation-preview-response">
                              <ReactMarkdown
                                remarkPlugins={[remarkGfm]}
                                components={{
                                  a: ({ children }) => <>{children}</>,
                                  code: ({ children }) => <>{children}</>,
                                  img: ({ alt }) => <>{alt}</>,
                                }}
                              >
                                {item.response}
                              </ReactMarkdown>
                            </div>
                          ) : null}
                        </Tooltip.Content>
                      </Tooltip.Portal>
                    </Tooltip.Root>
                  )
                })}
              </div>
            ))}
          </div>
        </div>
      </nav>
    </Tooltip.Provider>
  )
}
