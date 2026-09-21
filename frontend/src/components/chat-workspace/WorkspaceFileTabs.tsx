import {
  type CollisionDetection,
  DndContext,
  DragOverlay,
  PointerSensor,
  closestCorners,
  pointerWithin,
  useDroppable,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import {
  SortableContext,
  arrayMove,
  horizontalListSortingStrategy,
  useSortable,
} from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { AnimatePresence, motion, useIsPresent, useReducedMotion } from 'framer-motion'
import {
  type HTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
  useCallback,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import { WorkspaceButton, WorkspaceIcon, type WorkspaceIconName } from './WorkspaceChrome'

// Codex 26.915.31945: nEa -> rEa -> oTa -> $wa / Uwa (default tabs).
// XTa/WTa/UCa require feature 3528415127 and paint the different Aura tab.
const tabTransition = { duration: 0.15, ease: [0.23, 1, 0.32, 1] as const }
export type WorkspaceFileTab = { id: string; title: string; icon: WorkspaceIconName }
type Props = {
  tabs: WorkspaceFileTab[]
  activeId: string | null
  scrollPosition: RefObject<number>
  onActivate: (id: string) => void
  onClose: (id: string) => void
  onReorder: (ids: string[]) => void
  onDoubleClick: () => void
  afterSticky: ReactNode
  after: ReactNode
}

// lja: pointer hits first, closest tab inside the strip next, then closest corners.
const tabCollisions: CollisionDetection = (args) => {
  const hits = pointerWithin(args)
  const tabs = hits.filter((hit) => hit.data?.droppableContainer.data.current?.kind === 'tab')
  if (tabs.length) return tabs
  const strip = hits.find((hit) => hit.data?.droppableContainer.data.current?.kind === 'strip')
  const containers = args.droppableContainers.filter((entry) => entry.data.current?.kind === 'tab')
  if (strip)
    return containers.length
      ? closestCorners({ ...args, droppableContainers: containers })
      : [strip]
  return closestCorners({ ...args, droppableContainers: containers })
}

export function WorkspaceFileTabs(props: Props) {
  const { tabs, activeId, onReorder, onActivate } = props
  const [drag, setDrag] = useState<{
    tab: WorkspaceFileTab
    index: number
    activeId: string | null
  } | null>(null)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }))
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={tabCollisions}
      onDragStart={({ active }) => {
        const index = tabs.findIndex((tab) => tab.id === active.id)
        if (index >= 0) setDrag({ tab: tabs[index], index, activeId })
      }}
      onDragOver={({ active, over }) => {
        const from = tabs.findIndex((tab) => tab.id === active.id)
        const to = tabs.findIndex((tab) => tab.id === over?.id)
        if (from >= 0 && to >= 0 && from !== to)
          onReorder(
            arrayMove(
              tabs.map((tab) => tab.id),
              from,
              to
            )
          )
      }}
      onDragCancel={() => {
        if (drag) {
          const from = tabs.findIndex((tab) => tab.id === drag.tab.id)
          if (from >= 0)
            onReorder(
              arrayMove(
                tabs.map((tab) => tab.id),
                from,
                drag.index
              )
            )
          if (drag.activeId) onActivate(drag.activeId)
        }
        setDrag(null)
      }}
      onDragEnd={() => setDrag(null)}
    >
      <FileTabStrip {...props} dragging={drag != null} />
      {createPortal(
        <>
          {drag && <div aria-hidden="true" className="cw-tab-drag-cursor" />}
          <DragOverlay adjustScale={false} zIndex={2147483647}>
            {drag && (
              <div
                className="cw-chrome cw-tab-drag-preview"
                aria-hidden="true"
                inert
                data-app-shell-tab-drag-preview
              >
                <FileTabFace tab={drag.tab} active={drag.activeId === drag.tab.id} dragging />
              </div>
            )}
          </DragOverlay>
        </>,
        document.body
      )}
    </DndContext>
  )
}

function FileTabStrip({
  tabs,
  activeId,
  onActivate,
  onClose,
  onDoubleClick,
  afterSticky,
  after,
  scrollPosition,
  dragging,
}: Props & { dragging: boolean }) {
  const id = useId()
  const reducedMotion = useReducedMotion()
  const row = useRef<HTMLDivElement>(null)
  const sticky = useRef<HTMLDivElement>(null)
  const scrollLeft = scrollPosition
  const [scroller, setScroller] = useState<HTMLDivElement | null>(null)
  const [stickyWidth, setStickyWidth] = useState(0)
  const [lockedWidth, setLockedWidth] = useState<number | null>(null)
  const [retainedCount, setRetainedCount] = useState(tabs.length)
  const [previousCount, setPreviousCount] = useState(tabs.length)
  const [startVisible, setStartVisible] = useState(false)
  const [endVisible, setEndVisible] = useState(false)
  const { setNodeRef } = useDroppable({ id: `${id}-strip`, data: { kind: 'strip' } })
  const tabId = (key: string) => `${id}-${key}`
  if (tabs.length !== previousCount) {
    setPreviousCount(tabs.length)
    if (tabs.length > previousCount) setLockedWidth(null)
  }
  if (tabs.length > retainedCount) setRetainedCount(tabs.length)
  const attachScroller = useCallback(
    (node: HTMLDivElement | null) => {
      if (node) node.scrollLeft = scrollLeft.current
      setScroller(node)
    },
    [scrollLeft]
  )
  useLayoutEffect(() => {
    const node = sticky.current
    if (!node) return
    const observer = new ResizeObserver(() => setStickyWidth(node.getBoundingClientRect().width))
    observer.observe(node)
    setStickyWidth(node.getBoundingClientRect().width)
    return () => observer.disconnect()
  }, [])
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (
      dragging ||
      event.defaultPrevented ||
      !(event.target instanceof HTMLButtonElement) ||
      event.target.getAttribute('role') !== 'tab'
    )
      return
    if (event.key === 'Delete') {
      const tab = tabs.find((tab) => tabId(tab.id) === (event.target as HTMLElement).id)
      if (tab) {
        onClose(tab.id)
        event.preventDefault()
        requestAnimationFrame(() => {
          const buttons = row.current?.querySelectorAll<HTMLButtonElement>(
            '[role="tab"]:not(:disabled)'
          )
          Array.from(buttons ?? [])
            .find(
              (button) =>
                !button.closest('[inert]') && button.getAttribute('aria-selected') === 'true'
            )
            ?.focus({ preventScroll: true })
        })
      }
      return
    }
    const buttons = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]:not(:disabled)')
    ).filter((button) => !button.closest('[inert]'))
    const index = buttons.indexOf(event.target)
    const rtl = getComputedStyle(event.currentTarget).direction === 'rtl'
    const next =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? buttons.length - 1
          : event.key === 'ArrowLeft' || event.key === 'ArrowRight'
            ? (index + ((event.key === 'ArrowRight') !== rtl ? 1 : -1) + buttons.length) %
              buttons.length
            : -1
    if (next < 0) return
    event.preventDefault()
    const tab = tabs.find((tab) => tabId(tab.id) === buttons[next]?.id)
    if (tab) {
      buttons[next].focus()
      onActivate(tab.id)
    }
  }
  const count = Math.max(tabs.length, retainedCount)
  const gaps = Math.max(0, count - 1) * 3
  const rtl = document.documentElement.dir === 'rtl'
  return (
    <div
      ref={row}
      className="cw-chrome cw-tab-strip"
      data-app-shell-tab-row
      dir={rtl ? 'rtl' : 'ltr'}
      role="presentation"
      onKeyDown={onKeyDown}
    >
      <div ref={setNodeRef} className="cw-tab-content" onPointerLeave={() => setLockedWidth(null)}>
        <div
          ref={attachScroller}
          className="cw-tabs"
          data-app-shell-tab-strip-controller="vestry-files"
          style={{ scrollPaddingInlineEnd: stickyWidth }}
          onScroll={(event) => {
            scrollLeft.current = event.currentTarget.scrollLeft
          }}
        >
          <div
            aria-hidden="true"
            className="cw-tab-edge cw-tab-edge-start"
            style={{ opacity: startVisible ? 0 : 1 }}
          />
          <TabEdge root={scroller} onVisibleChange={setStartVisible} />
          <SortableContext
            items={tabs.map((tab) => tab.id)}
            strategy={horizontalListSortingStrategy}
          >
            <div
              className="cw-tab-items"
              style={{
                zIndex: dragging ? 20 : 0,
                width:
                  lockedWidth == null
                    ? `clamp(${count * 90 + gaps}px, calc(100% - ${stickyWidth}px), ${count * 160 + gaps}px)`
                    : count * lockedWidth + gaps,
              }}
              onMouseDownCapture={(event) => {
                if (
                  !(event.target instanceof Element) ||
                  (event.button !== 1 && !event.target.closest('[data-app-shell-tab-close-button]'))
                )
                  return
                const tab = event.target.closest<HTMLElement>('[data-app-shell-tab-controller]')
                if (tab) setLockedWidth(tab.offsetWidth)
              }}
            >
              <div className="cw-tab-list" role="tablist" aria-label="File tabs">
                <AnimatePresence
                  initial={false}
                  onExitComplete={() => setRetainedCount(tabs.length)}
                >
                  {tabs.map((tab, index) => (
                    <SortableFileTab
                      key={tab.id}
                      tab={tab}
                      buttonId={tabId(tab.id)}
                      active={activeId === tab.id}
                      separator={
                        index < tabs.length - 1 &&
                        activeId !== tab.id &&
                        activeId !== tabs[index + 1]?.id
                      }
                      animateLayout={!reducedMotion && !dragging}
                      lockedWidth={lockedWidth}
                      onActivate={() => onActivate(tab.id)}
                      onClose={() => onClose(tab.id)}
                      onDoubleClick={onDoubleClick}
                    />
                  ))}
                </AnimatePresence>
              </div>
              <div
                className="cw-tab-sticky"
                style={{
                  insetInlineEnd: stickyWidth,
                  marginInlineStart: count === 0 ? 0 : -3,
                  pointerEvents: dragging ? 'none' : undefined,
                  zIndex: dragging ? 0 : 10,
                }}
              >
                <div ref={sticky} className="cw-tab-sticky-content">
                  {afterSticky}
                </div>
              </div>
            </div>
          </SortableContext>
          <TabEdge
            root={scroller}
            rootMargin={
              stickyWidth
                ? rtl
                  ? `0px 0px 0px -${stickyWidth}px`
                  : `0px -${stickyWidth}px 0px 0px`
                : '0px'
            }
            onVisibleChange={setEndVisible}
          />
          <div
            aria-hidden="true"
            className="cw-tab-edge cw-tab-edge-end"
            style={{ insetInlineEnd: stickyWidth, opacity: endVisible ? 0 : 1 }}
          />
        </div>
      </div>
      {after}
    </div>
  )
}

function TabEdge({
  root,
  rootMargin,
  onVisibleChange,
}: { root: Element | null; rootMargin?: string; onVisibleChange: (visible: boolean) => void }) {
  const sentinel = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const node = sentinel.current
    if (!node) return
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) onVisibleChange(entry.isIntersecting)
      },
      { root, rootMargin }
    )
    observer.observe(node)
    return () => observer.disconnect()
  }, [root, rootMargin, onVisibleChange])
  return <span aria-hidden="true" ref={sentinel} />
}

function SortableFileTab({
  tab,
  buttonId,
  active,
  separator,
  animateLayout,
  lockedWidth,
  onActivate,
  onClose,
  onDoubleClick,
}: {
  tab: WorkspaceFileTab
  buttonId: string
  active: boolean
  separator: boolean
  animateLayout: boolean
  lockedWidth: number | null
  onActivate: () => void
  onClose: () => void
  onDoubleClick: () => void
}) {
  const {
    setNodeRef,
    setActivatorNodeRef,
    listeners,
    attributes,
    isDragging,
    transform,
    transition,
  } = useSortable({ id: tab.id, data: { kind: 'tab' }, strategy: horizontalListSortingStrategy })
  const present = useIsPresent()
  const node = useRef<HTMLDivElement | null>(null)
  return (
    <motion.div
      ref={(element) => {
        node.current = element
        setNodeRef(element)
      }}
      className="cw-tab"
      data-app-shell-tab-controller="vestry-files"
      data-tab-id={tab.id}
      data-dragging={isDragging || undefined}
      inert={!present}
      initial={animateLayout ? { maxWidth: 0, minWidth: 0 } : false}
      animate={{ maxWidth: Math.max(160, lockedWidth ?? 0), minWidth: 90 }}
      exit={animateLayout ? { maxWidth: 0, minWidth: 0 } : undefined}
      transition={animateLayout ? tabTransition : { duration: 0 }}
      style={{
        flexBasis: lockedWidth ?? 0,
        flexGrow: lockedWidth != null ? 0 : 1,
        transform: CSS.Translate.toString(transform),
        transition,
      }}
      onAnimationComplete={() => {
        if (animateLayout && present && active)
          node.current?.scrollIntoView?.({
            behavior: 'smooth',
            block: 'nearest',
            inline: 'nearest',
          })
      }}
    >
      <div className="cw-tab-inner">
        <FileTabFace
          tab={tab}
          buttonId={buttonId}
          active={active}
          closing={!present}
          activatorRef={setActivatorNodeRef}
          activatorProps={{ ...attributes, ...listeners }}
          onActivate={onActivate}
          onClose={onClose}
          onDoubleClick={onDoubleClick}
        />
      </div>
      {present && (
        <div
          aria-hidden="true"
          data-app-shell-tab-separator={tab.id}
          className="cw-tab-separator"
          style={{ opacity: separator ? 1 : 0 }}
        />
      )}
    </motion.div>
  )
}

function FileTabFace({
  tab,
  buttonId,
  active,
  dragging,
  closing,
  activatorRef,
  activatorProps,
  onActivate,
  onClose,
  onDoubleClick,
}: {
  tab: WorkspaceFileTab
  buttonId?: string
  active: boolean
  dragging?: boolean
  closing?: boolean
  activatorRef?: (node: HTMLDivElement | null) => void
  activatorProps?: HTMLAttributes<HTMLDivElement>
  onActivate?: () => void
  onClose?: () => void
  onDoubleClick?: () => void
}) {
  const label = useRef<HTMLSpanElement>(null)
  const [overflow, setOverflow] = useState(false)
  // biome-ignore lint/correctness/useExhaustiveDependencies: A new title can overflow without changing the label border box.
  useLayoutEffect(() => {
    const node = label.current
    if (!node) return
    const measure = () => setOverflow(node.scrollWidth > node.clientWidth)
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    measure()
    return () => observer.disconnect()
  }, [tab.title])
  return (
    <div
      ref={activatorRef}
      {...activatorProps}
      className="cw-tab-face"
      data-active={active}
      data-dragging={dragging || undefined}
      data-closable={!!onClose}
      onPointerDown={(event) => {
        if (event.button !== 0 || (event.ctrlKey && /Mac/.test(navigator.platform))) {
          event.stopPropagation()
          return
        }
        activatorProps?.onPointerDown?.(event)
      }}
      onDoubleClick={onDoubleClick}
    >
      <div className="cw-tab-chrome" aria-hidden="true" />
      <button
        id={buttonId}
        type="button"
        role="tab"
        aria-label={tab.title}
        aria-selected={active}
        aria-controls="chat-file-panel"
        aria-keyshortcuts="Delete"
        tabIndex={active ? 0 : -1}
        className="cw-tab-button"
        onMouseDown={(event) => {
          if (event.button !== 0 || (event.ctrlKey && /Mac/.test(navigator.platform))) {
            event.preventDefault()
            return
          }
          onActivate?.()
        }}
        onClick={(event) => {
          if (event.detail === 0) onActivate?.()
        }}
        onAuxClick={(event) => {
          if (event.button === 1) {
            event.preventDefault()
            event.stopPropagation()
            onClose?.()
          }
        }}
      >
        <WorkspaceIcon name={tab.icon} />
        <span className="cw-tab-label-clip">
          <span
            ref={label}
            dir="auto"
            className="cw-tab-label"
            data-overflow={overflow || undefined}
          >
            {tab.title}
          </span>
          {overflow && <span aria-hidden="true" className="cw-tab-label-fade" />}
        </span>
      </button>
      {onClose && !closing && (
        <WorkspaceButton
          icon="close"
          label={`Close ${tab.title} tab`}
          data-app-shell-tab-close-button
          className="cw-tab-close"
          onClick={onClose}
          onPointerDown={(event) => event.stopPropagation()}
          onMouseDown={(event) => {
            event.preventDefault()
            event.stopPropagation()
          }}
        />
      )}
    </div>
  )
}
