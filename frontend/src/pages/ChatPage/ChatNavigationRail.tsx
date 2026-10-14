import { autoUpdate, flip, offset, shift, useFloating } from '@floating-ui/react-dom'
import { useReducedMotion } from 'framer-motion'
import {
  type PointerEvent,
  type RefObject,
  memo,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ChatMessage } from './types'
import type { ChatTranscriptViewport } from './ChatTranscriptViewport'
import './chat-navigation-rail.css'

// Codex 26.1007.30912: one anchored preview and persistent marker groups.
// Source mapping: artifacts/chat-navigation-rail-audit-20261013/REPORT.md.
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
  viewport?: ChatTranscriptViewport
}

export const ChatNavigationRail = memo(function ChatNavigationRail(props: ChatNavigationRailProps) {
  const items = useMemo(() => chatNavigationItems(props.messages), [props.messages])
  return items.length < 4 ? null : <NavigationRail {...props} items={items} />
})

interface NavigationGroup {
  key: number
  startIndex: number
  itemIds: number[]
}

// Recovered Ke(): retain group identity when older history is prepended.
function groupNavigationItems(ids: number[], previous: NavigationGroup[] = []): NavigationGroup[] {
  const previousKeys = new Map(
    previous.flatMap((group) => group.itemIds.map((id) => [id, group.key] as const))
  )
  const followingKeys: Array<number | undefined> = Array(ids.length)
  let followingKey: number | undefined
  for (let index = ids.length - 1; index >= 0; index--) {
    followingKey = previousKeys.get(ids[index]) ?? followingKey
    followingKeys[index] = followingKey
  }
  let nextKey = Math.max(-1, ...previous.map((group) => group.key)) + 1
  const usedKeys = new Set<number>()
  const groups: NavigationGroup[] = []
  for (const [index, id] of ids.entries()) {
    const oldKey = previousKeys.get(id)
    let group = groups.at(-1)
    if (
      !group ||
      (oldKey !== undefined && oldKey !== group.key) ||
      (oldKey === undefined && group.itemIds.length >= 64 && followingKeys[index] !== group.key)
    ) {
      const key = oldKey !== undefined && !usedKeys.has(oldKey) ? oldKey : nextKey++
      group = { key, startIndex: index, itemIds: [] }
      groups.push(group)
      usedKeys.add(key)
    }
    group.itemIds.push(id)
  }
  return groups
}

function NavigationRail({
  items,
  scrollContainerRef,
  onNavigate,
  viewport,
}: ChatNavigationRailProps & { items: NavigationItem[] }) {
  const reducedMotion = useReducedMotion()
  const [visible, setVisible] = useState(false)
  const [activeIds, setActiveIds] = useState<Set<number>>(
    () => new Set([items[items.length - 1].id])
  )
  const [hoveredId, setHoveredId] = useState<number | null>(null)
  const [preview, setPreview] = useState<{ id: number; button: HTMLButtonElement } | null>(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const previewTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const previewWarmUntil = useRef(0)
  const tooltipId = useId()
  const [scrubbedId, setScrubbedId] = useState<number | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const pointerInside = useRef(false)
  const suppressClick = useRef(false)
  const drag = useRef<{ id: number; pointerId: number; button: HTMLButtonElement } | null>(null)
  const navigationFrame = useRef<number | null>(null)
  const pendingNavigation = useRef<number | null>(null)
  const clickResetTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const itemIdsKey = useMemo(() => items.map((item) => item.id).join(','), [items])
  const [groupState, setGroupState] = useState(() => ({
    itemIdsKey,
    groups: groupNavigationItems(items.map((item) => item.id)),
  }))
  let groups = groupState.groups
  if (groupState.itemIdsKey !== itemIdsKey) {
    groups = groupNavigationItems(
      items.map((item) => item.id),
      groups
    )
    setGroupState({ itemIdsKey, groups })
  }

  useEffect(() => {
    const scroll = scrollContainerRef.current
    const content = scroll?.querySelector<HTMLElement>('[data-chat-navigation-content]')
    if (!scroll || !content) return
    let frame: number | null = null
    const measure = () => {
      frame = null
      const viewport = scroll.getBoundingClientRect()
      const scale = scroll.offsetWidth > 0 ? viewport.width / scroll.offsetWidth : 1
      setVisible(
        (content.getBoundingClientRect().left - viewport.left) / (scale > 0 ? scale : 1) >= 48
      )
    }
    measure()
    const scheduleMeasure = () => {
      if (frame === null) frame = requestAnimationFrame(measure)
    }
    const observer = new ResizeObserver(scheduleMeasure)
    observer.observe(scroll)
    observer.observe(content)
    const mutations = new MutationObserver(scheduleMeasure)
    mutations.observe(scroll.firstElementChild ?? scroll, {
      attributes: true,
      attributeFilter: ['style'],
    })
    window.addEventListener('resize', scheduleMeasure)
    return () => {
      observer.disconnect()
      mutations.disconnect()
      window.removeEventListener('resize', scheduleMeasure)
      if (frame !== null) cancelAnimationFrame(frame)
    }
  }, [scrollContainerRef])

  useEffect(() => {
    const scroll = scrollContainerRef.current
    if (!scroll) return
    if (viewport) {
      const turnIds = itemIdsKey.split(',').map(Number)
      const publish = () => {
        const visibleIds = viewport.getVisibleTurns()
        const first = turnIds.findIndex((id) => visibleIds.has(id))
        const last = turnIds.findLastIndex((id) => visibleIds.has(id))
        if (first < 0) return
        const next = new Set(turnIds.slice(first, last + 1))
        setActiveIds((previous) =>
          previous.size === next.size && [...previous].every((id) => next.has(id)) ? previous : next
        )
      }
      publish()
      return viewport.subscribe(publish)
    }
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
    reconcile()
    // Only the non-virtualized fallback needs to discover newly appended rows.
    // Ignore Markdown/text mutations inside existing messages.
    const mutations = new MutationObserver((records) => {
      const hasTurn = (node: Node) =>
        node instanceof Element &&
        (node.matches('[data-chat-turn-id]') || node.querySelector('[data-chat-turn-id]'))
      if (records.some((record) => [...record.addedNodes, ...record.removedNodes].some(hasTurn))) {
        reconcile()
      }
    })
    mutations.observe(scroll, { childList: true, subtree: true })
    return () => {
      mutations.disconnect()
      observer.disconnect()
    }
  }, [itemIdsKey, scrollContainerRef, viewport])

  useLayoutEffect(() => {
    if (!visible || hoveredId !== null || scrubbedId !== null) return
    const list = listRef.current
    const button = list?.querySelector<HTMLElement>(`[data-navigation-item="${[...activeIds][0]}"]`)
    if (!list || !button) return
    // Scroll only the rail, never scrollIntoView (which would also move the transcript).
    let top = button.offsetTop
    for (
      let parent = button.offsetParent;
      parent instanceof HTMLElement && parent !== list && parent !== list.offsetParent;
      parent = parent.offsetParent
    )
      top += parent.offsetTop
    if (top < list.scrollTop) list.scrollTop = top
    else if (top + button.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = top + button.offsetHeight - list.clientHeight + 1
    }
  }, [activeIds, visible, hoveredId, scrubbedId])

  useEffect(
    () => () => {
      clearTimeout(clickResetTimer.current)
      clearTimeout(previewTimer.current)
      if (navigationFrame.current !== null) cancelAnimationFrame(navigationFrame.current)
    },
    []
  )

  const navigate = useCallback(
    (id: number, instant = false) => {
      const scroll = scrollContainerRef.current
      const target =
        viewport?.reveal(id) ?? scroll?.querySelector<HTMLElement>(`[data-chat-message-id="${id}"]`)
      if (!scroll || !target) return
      onNavigate()
      scroll.scrollTo({
        top:
          scroll.scrollTop +
          target.getBoundingClientRect().top -
          scroll.getBoundingClientRect().top,
        behavior: instant || reducedMotion ? 'instant' : 'smooth',
      })
      if (instant) return
      const bubble = target.querySelector<HTMLElement>('[data-user-message-bubble]')
      bubble?.animate?.(
        [
          { backgroundColor: 'color-mix(in srgb, var(--foreground) 14%, transparent)' },
          {
            backgroundColor: 'color-mix(in srgb, var(--foreground) 14%, transparent)',
            offset: 0.35,
          },
          { backgroundColor: 'color-mix(in srgb, var(--foreground) 5%, transparent)' },
        ],
        { duration: reducedMotion ? 0 : 1400, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' }
      )
    },
    [onNavigate, reducedMotion, scrollContainerRef, viewport]
  )

  const flushNavigation = useCallback(() => {
    if (navigationFrame.current !== null) cancelAnimationFrame(navigationFrame.current)
    navigationFrame.current = null
    const id = pendingNavigation.current
    pendingNavigation.current = null
    if (id !== null) navigate(id, true)
  }, [navigate])

  const closePreview = useCallback(() => {
    clearTimeout(previewTimer.current)
    previewTimer.current = undefined
    if (!drag.current) {
      if (previewOpen) previewWarmUntil.current = Date.now() + 300
      setPreviewOpen(false)
      setPreview(null)
    }
  }, [previewOpen])
  const showPreview = useCallback((id: number, button: HTMLButtonElement) => {
    clearTimeout(previewTimer.current)
    previewTimer.current = undefined
    setPreview((current) =>
      current?.id === id && current.button === button ? current : { id, button }
    )
    setPreviewOpen(true)
  }, [])
  const hoverItem = useCallback(
    (id: number, button: HTMLButtonElement) => {
      setHoveredId(id)
      if (drag.current) return
      setPreview((current) =>
        current?.id === id && current.button === button ? current : { id, button }
      )
      if (!previewOpen && Date.now() < previewWarmUntil.current) {
        setPreviewOpen(true)
      } else if (!previewOpen && previewTimer.current === undefined) {
        previewTimer.current = setTimeout(() => {
          previewTimer.current = undefined
          setPreviewOpen(true)
        }, 250)
      }
    },
    [previewOpen]
  )
  const focusItem = useCallback(
    (id: number, button: HTMLButtonElement) => {
      setHoveredId(id)
      showPreview(id, button)
    },
    [showPreview]
  )
  const selectItem = useCallback(
    (id: number, button: HTMLButtonElement) => {
      if (suppressClick.current) return
      showPreview(id, button)
      navigate(id)
    },
    [navigate, showPreview]
  )

  useEffect(() => {
    if (!previewOpen) return
    const dismissOnKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closePreview()
    }
    const dismissOutside = (event: globalThis.PointerEvent) => {
      if (event.target instanceof Node && !listRef.current?.contains(event.target)) closePreview()
    }
    document.addEventListener('keydown', dismissOnKey)
    document.addEventListener('pointerdown', dismissOutside)
    window.addEventListener('blur', closePreview)
    return () => {
      document.removeEventListener('keydown', dismissOnKey)
      document.removeEventListener('pointerdown', dismissOutside)
      window.removeEventListener('blur', closePreview)
    }
  }, [closePreview, previewOpen])

  const itemButton = (target: EventTarget | null) => {
    const button =
      target instanceof Element ? target.closest<HTMLButtonElement>('[data-navigation-item]') : null
    return button && listRef.current?.contains(button) ? button : null
  }
  const release = (event: PointerEvent) => {
    const current = drag.current
    if (!current || current.pointerId !== event.pointerId) return
    flushNavigation()
    drag.current = null
    setScrubbedId(null)
    setHoveredId(pointerInside.current ? current.id : null)
    if (current.button.hasPointerCapture?.(event.pointerId))
      current.button.releasePointerCapture(event.pointerId)
    if (!pointerInside.current) closePreview()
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
    showPreview(id, button)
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
    setPreview((current) => (current?.id === id ? current : { id, button }))
    pendingNavigation.current = id
    if (navigationFrame.current === null) {
      navigationFrame.current = requestAnimationFrame(flushNavigation)
    }
  }
  const highlightedIndex = items.findIndex((item) => item.id === (scrubbedId ?? hoveredId))
  const previewItem = preview ? items.find((item) => item.id === preview.id) : undefined
  if (!visible) return null
  return (
    <>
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
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) closePreview()
          }}
          onPointerEnter={() => {
            pointerInside.current = true
          }}
          onPointerLeave={() => {
            pointerInside.current = false
            setHoveredId(null)
            if (!drag.current) closePreview()
          }}
        >
          <div className="chat-navigation-groups">
            {groups.map((group) => (
              <div
                key={group.key}
                className="chat-navigation-group"
                style={{ height: group.itemIds.length * 10 }}
              >
                {group.itemIds.map((id, localIndex) => {
                  const index = group.startIndex + localIndex
                  const distance =
                    highlightedIndex < 0 ? undefined : Math.abs(index - highlightedIndex)
                  return (
                    <NavigationMarker
                      key={id}
                      id={id}
                      index={index}
                      distance={distance !== undefined && distance <= 3 ? distance : undefined}
                      active={activeIds.has(id)}
                      scrubbing={scrubbedId === id}
                      describedBy={previewOpen && preview?.id === id ? tooltipId : undefined}
                      onHover={hoverItem}
                      onFocus={focusItem}
                      onSelect={selectItem}
                    />
                  )
                })}
              </div>
            ))}
          </div>
        </div>
      </nav>
      {previewOpen && preview && previewItem && (
        <NavigationTooltip id={tooltipId} anchor={preview.button} item={previewItem} />
      )}
    </>
  )
}

// Preview content never participates in marker props or duplicates an accessible subtree.
const NavigationMarker = memo(function NavigationMarker({
  id,
  index,
  distance,
  active,
  scrubbing,
  describedBy,
  onHover,
  onFocus,
  onSelect,
}: {
  id: number
  index: number
  distance: number | undefined
  active: boolean
  scrubbing: boolean
  describedBy: string | undefined
  onHover: (id: number, button: HTMLButtonElement) => void
  onFocus: (id: number, button: HTMLButtonElement) => void
  onSelect: (id: number, button: HTMLButtonElement) => void
}) {
  return (
    <button
      type="button"
      data-navigation-item={id}
      data-scrub-target={scrubbing || undefined}
      aria-current={active ? 'true' : undefined}
      aria-describedby={describedBy}
      aria-label={`Jump to user message ${index + 1}`}
      className="chat-navigation-button"
      onPointerEnter={(event) => {
        if (event.pointerType !== 'touch') onHover(id, event.currentTarget)
      }}
      onFocus={(event) => onFocus(id, event.currentTarget)}
      onClick={(event) => onSelect(id, event.currentTarget)}
    >
      <span className="chat-navigation-marker-wrapper">
        <span className="chat-navigation-marker" data-neighbor-distance={distance}>
          <span className="chat-navigation-marker-line" />
        </span>
      </span>
    </button>
  )
})

// Codex cSi/lSi: one surface stays mounted while positioningElement changes.
function NavigationTooltip({
  id,
  anchor,
  item,
}: {
  id: string
  anchor: HTMLButtonElement
  item: NavigationItem
}) {
  const { refs, floatingStyles } = useFloating({
    elements: { reference: anchor },
    placement: 'right',
    middleware: [offset(0), flip({ padding: 8 }), shift({ padding: 8 })],
    whileElementsMounted: autoUpdate,
  })
  return createPortal(
    <div
      ref={refs.setFloating}
      id={id}
      role="tooltip"
      className="chat-navigation-preview"
      style={floatingStyles}
    >
      <NavigationPreview label={item.label} response={item.response} />
    </div>,
    document.body
  )
}

const NavigationPreview = memo(function NavigationPreview({
  label,
  response,
}: { label: string; response: string }) {
  return (
    <>
      <div className="chat-navigation-preview-title">{label}</div>
      {response ? (
        <div className="chat-navigation-preview-response">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              a: ({ children }) => <>{children}</>,
              code: ({ children }) => <>{children}</>,
              img: ({ alt }) => <>{alt}</>,
            }}
          >
            {response}
          </ReactMarkdown>
        </div>
      ) : null}
    </>
  )
})
