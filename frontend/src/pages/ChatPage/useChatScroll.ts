import {
  APP_SIDEBAR_RESIZE_END_EVENT,
  isAppSidebarResizing,
} from '@/components/layout/appSidebarResizeLifecycle'
import {
  type RefCallback,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
} from 'react'
import type { ChatScrollLayoutChange } from './ChatScrollLayoutContext'
const createWorkingJumpTraceId = (): string => 'disabled'
const isWorkingJumpDebugEnabled = (): boolean => false
const recordWorkingJumpDebug = (_record: Record<string, unknown>): void => {}

interface UseChatScrollOptions {
  chatHistory: readonly unknown[]
  isProcessing: boolean
}

interface UseChatScrollResult {
  activeMessageRef: RefObject<HTMLDivElement | null>
  scrollContainerRef: RefObject<HTMLDivElement | null>
  scrollViewportContentRef: RefCallback<HTMLDivElement>
  scrollContentRef: RefCallback<HTMLDivElement>
  messagesEndRef: RefObject<HTMLDivElement | null>
  tailSpacerRef: RefObject<HTMLDivElement | null>
  handleScroll: () => void
  handleUserScrollIntent: (intent?: ScrollIntent) => void
  /** Pause follow and capture the viewport before an interactive height change. */
  beginLayoutChange: (change?: ChatScrollLayoutChange) => void
  /** Reconcile anchor geometry and restore the captured viewport after the change. */
  finishLayoutChange: () => void
  /** ChatGPT-style: after send, pin the current user turn near the top. */
  requestScrollToActiveMessage: () => void
  scrollTranscriptToBottom: () => void
}

type FollowMode = 'bottom' | 'active-turn' | 'paused'

interface ActiveWorkingJumpTrace {
  id: string
  change: ChatScrollLayoutChange
  preservedScrollTop: number
}

interface LayoutChangeSnapshot {
  scrollTop: number
  /** The disclosure trigger whose visual position owns this transaction. */
  anchorElement: HTMLElement | null
  anchorOffset: number | null
  /** Scroll owner that was active when the transition started. */
  followMode: FollowMode
  /** Manual disclosure changes leave reading position paused. */
  restoreFollowMode: FollowMode
  /** Inline min-height to restore after the layout transaction commits. */
  viewportContentMinHeight: string
  /** User input cancels geometric restoration but not the in-flight animation. */
  userIntervened: boolean
}

export interface ScrollIntent {
  type?: string
  deltaY?: number
}

export const ACTIVE_TURN_TOP_OFFSET_PX = 48
const FOLLOW_SCROLL_EPSILON_PX = 1
const FOLLOW_RETRY_FRAMES = 8
const RESUME_SCROLL_THRESHOLD_PX = 10
const USER_SCROLL_INTENT_WINDOW_MS = 900
const LAYOUT_CHANGE_SETTLE_MS = 80
const LAYOUT_CHANGE_FAILSAFE_MS = 1_000

const arrayLength = (value: unknown): number => (Array.isArray(value) ? value.length : 0)

const objectKeyCount = (value: unknown): number =>
  value && typeof value === 'object' && !Array.isArray(value) ? Object.keys(value).length : 0

const stringValue = (value: unknown): string => (typeof value === 'string' ? value : '')

const objectValue = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null

const objectString = (value: unknown, key: string): string => stringValue(objectValue(value)?.[key])

const permissionLayoutSignature = (value: unknown): string => {
  const permission = objectValue(value)
  return [stringValue(permission?.callId), stringValue(permission?.status)].join(':')
}

const toolPermissionsLayoutSignature = (value: unknown): string => {
  if (!Array.isArray(value)) return '0'
  return [value.length, ...value.map(permissionLayoutSignature)].join(',')
}

const runTimelineLayoutSignature = (value: unknown): string => {
  if (!Array.isArray(value)) {
    return '0'
  }

  return [
    value.length,
    ...value.map((rawItem) => {
      const item = objectValue(rawItem)
      const kind = stringValue(item?.kind)
      if (kind === 'commentary') {
        return [kind, stringValue(item?.itemId), stringValue(item?.text).length].join(':')
      }
      if (kind === 'tool' || kind === 'activity') {
        const step = objectValue(item?.step)
        const metadata = objectValue(step?.metadata)
        const display = objectValue(metadata?.display)
        return [
          kind,
          kind === 'tool' ? stringValue(item?.callId) : stringValue(item?.itemId),
          stringValue(step?.action),
          stringValue(display?.state),
          stringValue(metadata?.summary).length,
        ].join(':')
      }
      if (kind === 'ask_question' || kind === 'permission') {
        return [kind, stringValue(item?.callId), permissionLayoutSignature(item?.permission)].join(
          ':'
        )
      }
      return kind
    }),
  ].join(',')
}

const maxScrollTopFor = (container: HTMLElement) =>
  Math.max(0, container.scrollHeight - container.clientHeight)

const debugMetric = (value: number): number => Number(value.toFixed(2))

const observedBlockSize = (entry: ResizeObserverEntry): number => {
  const borderBox = Array.isArray(entry.borderBoxSize)
    ? entry.borderBoxSize[0]
    : entry.borderBoxSize
  return borderBox?.blockSize ?? entry.contentRect.height
}

const tailSpacerHeightFor = (tailSpacer: HTMLElement | null) => {
  if (!tailSpacer) return 0
  const inlineHeight = Number.parseFloat(tailSpacer.style.height)
  if (Number.isFinite(inlineHeight)) return inlineHeight
  return tailSpacer.getBoundingClientRect().height
}

const isAtBottom = (container: HTMLElement) => {
  const maxScrollTop = maxScrollTopFor(container)
  return maxScrollTop - Math.min(container.scrollTop, maxScrollTop) <= RESUME_SCROLL_THRESHOLD_PX
}

const disclosureTriggerFor = (targetId?: string): HTMLElement | null => {
  if (!targetId) return null
  return (
    [...document.querySelectorAll<HTMLElement>('[aria-controls]')].find(
      (element) => element.getAttribute('aria-controls') === targetId
    ) ?? null
  )
}

const isManualDisclosureChange = (change?: ChatScrollLayoutChange) =>
  change?.action === 'expand' || change?.action === 'collapse'

const viewportOffsetFor = (
  container: HTMLElement,
  anchorElement: HTMLElement | null
): number | null => {
  if (!anchorElement?.isConnected) return null
  return anchorElement.getBoundingClientRect().top - container.getBoundingClientRect().top
}

interface AnchorScrollGeometry {
  /** Scroll offset (content space) that pins the anchor near the top. */
  targetTop: number
  /** Tail spacer height that makes targetTop exactly the max scroll point. */
  requiredTailSpacerHeight: number
  effectiveMaxScrollTop: number
}

/**
 * Single source of truth for the anchor ("pin user turn near top") geometry.
 * Absolute math only — incremental delta adjustments drift and lose the scroll
 * bound when clamped, so every spacer writer must go through this.
 */
export const computeAnchorScrollGeometry = (
  container: HTMLElement,
  anchor: HTMLElement,
  tailSpacer: HTMLElement | null
): AnchorScrollGeometry => {
  const containerRect = container.getBoundingClientRect()
  const anchorRect = anchor.getBoundingClientRect()
  const anchorContentTop = anchorRect.top - containerRect.top + container.scrollTop
  const targetTop = Math.max(anchorContentTop - ACTIVE_TURN_TOP_OFFSET_PX, 0)

  const currentTailSpacerHeight = tailSpacerHeightFor(tailSpacer)
  const baseScrollHeight = container.scrollHeight - currentTailSpacerHeight
  const requiredTailSpacerHeight = Math.max(
    0,
    targetTop + container.clientHeight - baseScrollHeight
  )
  const effectiveMaxScrollTop = Math.max(
    0,
    baseScrollHeight + requiredTailSpacerHeight - container.clientHeight
  )
  return { targetTop, requiredTailSpacerHeight, effectiveMaxScrollTop }
}

interface LatestUserTurn {
  key: string
  /** True when the turn has no settled reply yet (just sent / still streaming). */
  inFlight: boolean
}

/**
 * Latest user turn derived straight from the transcript. Anchor activation is
 * keyed off this instead of isProcessing edge transitions — missed edges (page
 * refresh mid-run, approval pause/resume replays) used to leave the anchor
 * permanently inactive for the rest of the session.
 */
const latestUserTurnFor = (chatHistory: readonly unknown[]): LatestUserTurn | null => {
  for (let i = chatHistory.length - 1; i >= 0; i--) {
    const message = chatHistory[i]
    if (!message || typeof message !== 'object' || Array.isArray(message)) {
      continue
    }
    const m = message as Record<string, unknown>
    if (m.role !== 'user') {
      continue
    }

    let inFlight = true
    for (let j = i + 1; j < chatHistory.length; j++) {
      const reply = chatHistory[j] as Record<string, unknown> | null
      const replyStillStreaming = reply?.isLoading === true || reply?.streamComplete === false
      if (!replyStillStreaming) {
        inFlight = false
        break
      }
    }
    return { key: String(m.id), inFlight }
  }
  return null
}

export const messageLayoutSignature = (message: unknown): string => {
  if (!message || typeof message !== 'object' || Array.isArray(message)) {
    return String(message)
  }

  const m = message as Record<string, unknown>
  return [
    m.id,
    m.role,
    m.isLoading === true ? 'loading' : 'idle',
    m.streamComplete === false ? 'streaming' : 'complete',
    stringValue(m.content),
    stringValue(m.reasoningText),
    arrayLength(m.thinkingSteps),
    runTimelineLayoutSignature(m.runTimeline),
    objectString(m.document, 'digest'),
    objectString(m.attribution, 'graph_hash'),
    arrayLength(m.proposalGroups),
    toolPermissionsLayoutSignature(m.toolPermissions),
    objectKeyCount(m.formulas),
  ].join(':')
}

export function useChatScroll({
  chatHistory,
  isProcessing,
}: UseChatScrollOptions): UseChatScrollResult {
  void isProcessing
  const activeMessageRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const tailSpacerRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const scrollContentNodeRef = useRef<HTMLDivElement | null>(null)
  const resizeObserverRef = useRef<ResizeObserver | null>(null)
  const followModeRef = useRef<FollowMode>('bottom')
  /**
   * True once a user turn has been anchored ("pinned near top"). While active, the
   * tail spacer is kept in sync with the anchor so the anchor position stays the
   * scroll upper bound: it shrinks 1:1 as streamed content grows and grows back if
   * content collapses. It is never cleared abruptly (that used to collapse the
   * layout and make the pinned state "vanish" on the first user scroll).
   */
  const anchorActiveRef = useRef(false)
  /** Id of the user turn the anchor currently belongs to (null = derive on next render). */
  const anchoredTurnKeyRef = useRef<string | null>(null)
  const pendingFollowRaf = useRef<number | null>(null)
  const lastUserScrollIntent = useRef(0)
  const lastScrollIntentRef = useRef<ScrollIntent | null>(null)
  const lastObservedScrollTopRef = useRef<number | null>(null)
  const layoutChangeRef = useRef<LayoutChangeSnapshot | null>(null)
  const layoutChangeFinishSeenRef = useRef(false)
  const layoutChangeReleaseTimerRef = useRef<number | null>(null)
  const contentHeightRef = useRef<number | null>(null)
  const pendingContentHeightRef = useRef<number | null>(null)
  const workingJumpTraceRef = useRef<ActiveWorkingJumpTrace | null>(null)
  const workingJumpSettleRafRef = useRef<number | null>(null)
  const workingJumpSettleTimerRef = useRef<number | null>(null)
  const transcriptLayoutSignature = useMemo(
    () => chatHistory.map(messageLayoutSignature).join('|'),
    [chatHistory]
  )

  const recordWorkingJumpGeometry = useCallback(
    (event: string, details: Record<string, unknown> = {}) => {
      const trace = workingJumpTraceRef.current
      const container = scrollContainerRef.current
      if (!trace || !container) return

      const containerRect = container.getBoundingClientRect()
      const activeMessageRect = activeMessageRef.current?.getBoundingClientRect()
      const contentRect = scrollContentNodeRef.current?.getBoundingClientRect()
      const controlledPanel = trace.change.targetId
        ? document.getElementById(trace.change.targetId)
        : null
      const disclosureTrigger = trace.change.targetId
        ? [...document.querySelectorAll<HTMLElement>('[aria-controls]')].find(
            (element) => element.getAttribute('aria-controls') === trace.change.targetId
          )
        : null
      const controlledPanelRect = controlledPanel?.getBoundingClientRect()
      const disclosureTriggerRect = disclosureTrigger?.getBoundingClientRect()
      // Transient disclosures unmount their panel at the end of a collapse.
      // Resolve the owning Working block from the still-mounted trigger first,
      // otherwise the exact post-collapse header position disappears from the
      // trace and can make a real jump look stable.
      const workingPanel =
        disclosureTrigger?.closest<HTMLElement>('[data-thinking-panel]') ??
        controlledPanel?.closest<HTMLElement>('[data-thinking-panel]') ??
        activeMessageRef.current?.querySelector<HTMLElement>('[data-thinking-panel]')
      const workingHeaderRect = workingPanel
        ?.querySelector<HTMLElement>('[data-thinking-summary]')
        ?.getBoundingClientRect()
      const tailSpacerHeight = tailSpacerHeightFor(tailSpacerRef.current)
      const maxScrollTop = maxScrollTopFor(container)
      recordWorkingJumpDebug({
        traceId: trace.id,
        event,
        source: trace.change.source,
        action: trace.change.action,
        targetId: trace.change.targetId ?? null,
        label: trace.change.label ?? null,
        timelineKind: trace.change.timelineKind ?? null,
        followMode: followModeRef.current,
        anchorActive: anchorActiveRef.current,
        preservedScrollTop: debugMetric(trace.preservedScrollTop),
        scrollTop: debugMetric(container.scrollTop),
        scrollHeight: debugMetric(container.scrollHeight),
        clientHeight: debugMetric(container.clientHeight),
        maxScrollTop: debugMetric(maxScrollTop),
        distanceFromBottom: debugMetric(maxScrollTop - Math.min(container.scrollTop, maxScrollTop)),
        tailSpacerHeight: debugMetric(tailSpacerHeight),
        observedContentHeight:
          contentHeightRef.current === null ? null : debugMetric(contentHeightRef.current),
        containerTop: debugMetric(containerRect.top),
        contentTop: contentRect ? debugMetric(contentRect.top) : null,
        contentHeight: contentRect ? debugMetric(contentRect.height) : null,
        activeMessageTop: activeMessageRect ? debugMetric(activeMessageRect.top) : null,
        activeMessageOffsetFromContainer: activeMessageRect
          ? debugMetric(activeMessageRect.top - containerRect.top)
          : null,
        disclosureTriggerTop: disclosureTriggerRect ? debugMetric(disclosureTriggerRect.top) : null,
        disclosureTriggerOffsetFromContainer: disclosureTriggerRect
          ? debugMetric(disclosureTriggerRect.top - containerRect.top)
          : null,
        controlledPanelTop: controlledPanelRect ? debugMetric(controlledPanelRect.top) : null,
        controlledPanelHeight: controlledPanelRect ? debugMetric(controlledPanelRect.height) : null,
        workingHeaderTop: workingHeaderRect ? debugMetric(workingHeaderRect.top) : null,
        documentScrollTop: debugMetric(document.scrollingElement?.scrollTop ?? window.scrollY),
        visualViewportOffsetTop: debugMetric(window.visualViewport?.offsetTop ?? 0),
        lastObservedScrollTop:
          lastObservedScrollTopRef.current === null
            ? null
            : debugMetric(lastObservedScrollTopRef.current),
        ...details,
      })
    },
    []
  )

  const cancelWorkingJumpSettlement = useCallback(() => {
    if (workingJumpSettleRafRef.current !== null) {
      cancelAnimationFrame(workingJumpSettleRafRef.current)
      workingJumpSettleRafRef.current = null
    }
    if (workingJumpSettleTimerRef.current !== null) {
      window.clearTimeout(workingJumpSettleTimerRef.current)
      workingJumpSettleTimerRef.current = null
    }
  }, [])

  const clearTailSpacer = useCallback(() => {
    if (tailSpacerRef.current) {
      tailSpacerRef.current.style.height = '0px'
    }
  }, [])

  const clearPendingFollow = useCallback(() => {
    if (pendingFollowRaf.current !== null) {
      cancelAnimationFrame(pendingFollowRaf.current)
      pendingFollowRaf.current = null
    }
  }, [])

  const scrollContainerTo = useCallback(
    (container: HTMLElement, top: number, behavior: ScrollBehavior) => {
      recordWorkingJumpGeometry('programmatic-scroll:before', {
        requestedTop: debugMetric(top),
        behavior,
      })
      lastObservedScrollTopRef.current = top
      container.scrollTo({ top, behavior })
      recordWorkingJumpGeometry('programmatic-scroll:after', {
        requestedTop: debugMetric(top),
        behavior,
      })
    },
    [recordWorkingJumpGeometry]
  )

  const restoreLayoutChangeViewport = useCallback(
    (container: HTMLElement, snapshot: LayoutChangeSnapshot) => {
      const currentAnchorOffset = viewportOffsetFor(container, snapshot.anchorElement)
      const targetTop =
        snapshot.anchorOffset !== null && currentAnchorOffset !== null
          ? container.scrollTop + currentAnchorOffset - snapshot.anchorOffset
          : snapshot.scrollTop
      const finalTop = Math.max(0, targetTop)

      recordWorkingJumpGeometry('layout-change:viewport-restore-before', {
        capturedAnchorOffset:
          snapshot.anchorOffset === null ? null : debugMetric(snapshot.anchorOffset),
        currentAnchorOffset: currentAnchorOffset === null ? null : debugMetric(currentAnchorOffset),
        requestedTop: debugMetric(targetTop),
      })
      lastObservedScrollTopRef.current = finalTop
      // Direct assignment is intentional: this is geometric correction, not a
      // navigation scroll, and must not enqueue or inherit smooth scrolling.
      container.scrollTop = finalTop
      recordWorkingJumpGeometry('layout-change:viewport-restore-after', {
        requestedTop: debugMetric(targetTop),
      })
    },
    [recordWorkingJumpGeometry]
  )

  const setAnchorActive = useCallback((active: boolean) => {
    anchorActiveRef.current = active
  }, [])

  /**
   * Size the tail spacer so the anchor position is exactly reachable as the max
   * scroll point — no more, no less. Returns the resulting scroll geometry.
   */
  const applyAnchorTailSpacer = useCallback(
    (container: HTMLElement, activeMessage: HTMLElement) => {
      const tailSpacer = tailSpacerRef.current
      const geometry = computeAnchorScrollGeometry(container, activeMessage, tailSpacer)
      if (tailSpacer) {
        tailSpacer.style.height = `${geometry.requiredTailSpacerHeight}px`
      }
      return geometry
    },
    []
  )

  /**
   * One owner for interactive expand/collapse geometry. It makes the captured
   * viewport reachable, then restores the captured visual anchor. Both React
   * layout commits and ResizeObserver animation frames go through this path;
   * no second reservation or follow calculation is allowed to compete with it.
   */
  const reconcileLayoutChange = useCallback(() => {
    const snapshot = layoutChangeRef.current
    const container = scrollContainerRef.current
    if (!snapshot || !container) return false
    if (snapshot.userIntervened) return true

    const tailSpacer = tailSpacerRef.current
    const currentTailSpacerHeight = tailSpacerHeightFor(tailSpacer)
    const baseScrollHeight = container.scrollHeight - currentTailSpacerHeight
    const activeMessage = activeMessageRef.current
    const canonicalTailSpacerHeight = activeMessage
      ? computeAnchorScrollGeometry(container, activeMessage, tailSpacer).requiredTailSpacerHeight
      : 0
    const currentAnchorOffset = viewportOffsetFor(container, snapshot.anchorElement)
    const visualTargetTop =
      snapshot.anchorOffset !== null && currentAnchorOffset !== null
        ? container.scrollTop + currentAnchorOffset - snapshot.anchorOffset
        : snapshot.scrollTop
    const preservedViewportSpacerHeight = Math.max(
      0,
      visualTargetTop + container.clientHeight - baseScrollHeight
    )
    if (tailSpacer) {
      tailSpacer.style.height = `${Math.max(
        canonicalTailSpacerHeight,
        preservedViewportSpacerHeight
      )}px`
    }

    restoreLayoutChangeViewport(container, snapshot)
    return true
  }, [restoreLayoutChangeViewport])

  /**
   * Keep the tail spacer consistent with the anchor without moving the viewport.
   * Runs on content resizes in any follow mode so the "anchor as scroll upper
   * bound" contract survives pausing, streaming growth, and thinking-block
   * expand/collapse (growing the spacer back prevents scroll clamping jumps).
   */
  const syncTailSpacerToAnchor = useCallback(() => {
    if (!anchorActiveRef.current) {
      return
    }

    const container = scrollContainerRef.current
    const activeMessage = activeMessageRef.current
    if (!container || !activeMessage) {
      return
    }

    applyAnchorTailSpacer(container, activeMessage)
  }, [applyAnchorTailSpacer])

  const scrollContainerToBottom = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      if (!container) {
        return false
      }

      syncTailSpacerToAnchor()
      scrollContainerTo(container, maxScrollTopFor(container), behavior)
      return true
    },
    [scrollContainerTo, syncTailSpacerToAnchor]
  )

  const scrollActiveTurnIntoView = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      const activeMessage = activeMessageRef.current
      if (!container || !activeMessage) {
        return false
      }

      setAnchorActive(true)
      const { targetTop, effectiveMaxScrollTop } = applyAnchorTailSpacer(container, activeMessage)
      const finalTop = Math.min(targetTop, effectiveMaxScrollTop)
      // Only issue a scroll when actually drifted — re-issuing scrollTo on every
      // streamed chunk/layout pass fought user input and caused visible jitter.
      if (Math.abs(container.scrollTop - finalTop) > FOLLOW_SCROLL_EPSILON_PX) {
        scrollContainerTo(container, finalTop, behavior)
      }
      return true
    },
    [applyAnchorTailSpacer, scrollContainerTo, setAnchorActive]
  )

  const followCurrentMode = useCallback(
    (behavior: ScrollBehavior): boolean => {
      if (followModeRef.current === 'active-turn') {
        return scrollActiveTurnIntoView(behavior)
      }
      if (followModeRef.current === 'bottom') {
        return scrollContainerToBottom(behavior)
      }
      return true
    },
    [scrollActiveTurnIntoView, scrollContainerToBottom]
  )

  const scheduleFollow = useCallback(
    (behavior: ScrollBehavior, remainingFrames = FOLLOW_RETRY_FRAMES) => {
      clearPendingFollow()

      const run = (framesLeft: number) => {
        const didScroll = followCurrentMode(behavior)
        if (didScroll) {
          return
        }

        if (framesLeft <= 0) {
          if (followModeRef.current === 'bottom') {
            messagesEndRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' })
          }
          return
        }

        pendingFollowRaf.current = requestAnimationFrame(() => {
          pendingFollowRaf.current = null
          run(framesLeft - 1)
        })
      }

      run(remainingFrames)
    },
    [clearPendingFollow, followCurrentMode]
  )

  const requestScrollToActiveMessage = useCallback(() => {
    followModeRef.current = 'active-turn'
    setAnchorActive(true)
  }, [setAnchorActive])

  const markUserScrollIntent = useCallback((intent?: ScrollIntent) => {
    lastUserScrollIntent.current = Date.now()
    lastScrollIntentRef.current = intent ?? null
    const layoutChange = layoutChangeRef.current
    if (layoutChange && (intent?.type === 'wheel' || intent?.type === 'touchmove')) {
      layoutChange.userIntervened = true
    }
    if (lastObservedScrollTopRef.current === null) {
      lastObservedScrollTopRef.current = scrollContainerRef.current?.scrollTop ?? null
    }
  }, [])

  const acceptUserScrollPosition = useCallback(
    (container: HTMLElement) => {
      const previousScrollTop = lastObservedScrollTopRef.current
      const movingTowardBottom =
        previousScrollTop !== null &&
        container.scrollTop - previousScrollTop > FOLLOW_SCROLL_EPSILON_PX
      lastObservedScrollTopRef.current = container.scrollTop

      // The anchor tail spacer intentionally makes the active user-message pin
      // the numeric max scroll position. It is therefore not the transcript's
      // semantic bottom. During a disclosure transaction the public follow mode
      // is paused, so consult the captured owner as well; otherwise the first
      // wheel tick at the anchor is misclassified as bottom and streaming pulls
      // the viewport away from the turn.
      const effectiveFollowMode = layoutChangeRef.current?.followMode ?? followModeRef.current
      const hasSyntheticAnchorBottom =
        anchorActiveRef.current &&
        tailSpacerHeightFor(tailSpacerRef.current) > FOLLOW_SCROLL_EPSILON_PX
      if (effectiveFollowMode === 'active-turn') {
        const intentType = lastScrollIntentRef.current?.type
        const hasNativeScrollIntent = intentType === 'wheel' || intentType === 'touchmove'
        // Preserve the active-turn owner for a geometry clamp that merely lands
        // at the synthetic max. A real wheel/touch gesture always releases it,
        // including Chromium's first 1–few px of upward movement.
        if (!hasNativeScrollIntent && !movingTowardBottom && isAtBottom(container)) {
          return
        }
        followModeRef.current = 'paused'
        clearPendingFollow()
        return
      }

      // Pausing follow must not destroy the range required to revisit the user
      // message anchor. Only a real transcript bottom (no synthetic spacer) can
      // transfer ownership to bottom-follow.
      if (!hasSyntheticAnchorBottom && movingTowardBottom && isAtBottom(container)) {
        setAnchorActive(false)
        clearTailSpacer()
        followModeRef.current = 'bottom'
        scrollContainerToBottom('auto')
        return
      }

      followModeRef.current = 'paused'
      clearPendingFollow()
    },
    [clearPendingFollow, clearTailSpacer, scrollContainerToBottom, setAnchorActive]
  )

  const handleScroll = useCallback(() => {
    const container = scrollContainerRef.current
    if (!container) {
      return
    }

    const hasRecentUserIntent =
      Date.now() - lastUserScrollIntent.current < USER_SCROLL_INTENT_WINDOW_MS

    const activeElement = document.activeElement
    recordWorkingJumpGeometry('native-scroll', {
      hasRecentUserIntent,
      lastIntentType: lastScrollIntentRef.current?.type ?? null,
      lastWheelDeltaY: lastScrollIntentRef.current?.deltaY ?? null,
      activeElementTag: activeElement?.tagName ?? null,
      activeElementAriaLabel: activeElement?.getAttribute('aria-label') ?? null,
    })

    // A disclosure-driven clamp is not user movement. Only an intent received
    // after the layout transaction began is allowed to cancel its restoration.
    if (layoutChangeRef.current && !layoutChangeRef.current.userIntervened) {
      return
    }

    if (!hasRecentUserIntent) {
      return
    }

    const lastObservedScrollTop = lastObservedScrollTopRef.current
    const hasUserMovement =
      lastObservedScrollTop !== null &&
      Math.abs(container.scrollTop - lastObservedScrollTop) > FOLLOW_SCROLL_EPSILON_PX
    if (!hasUserMovement) {
      return
    }

    // Native wheel/touch movement outranks a disclosure's captured viewport.
    // The transaction keeps the height shield until the animation completes,
    // but subsequent resize frames must no longer restore the old scrollTop.
    if (layoutChangeRef.current?.userIntervened) {
      recordWorkingJumpGeometry('layout-change:user-took-scroll-ownership')
    }
    acceptUserScrollPosition(container)
  }, [acceptUserScrollPosition, recordWorkingJumpGeometry])

  const cancelLayoutChangeRelease = useCallback(() => {
    if (layoutChangeReleaseTimerRef.current !== null) {
      window.clearTimeout(layoutChangeReleaseTimerRef.current)
      layoutChangeReleaseTimerRef.current = null
    }
  }, [])

  const finalizeLayoutChange = useCallback(() => {
    const snapshot = layoutChangeRef.current
    if (!snapshot) {
      return
    }
    cancelLayoutChangeRelease()

    recordWorkingJumpGeometry('layout-change:finish-before-spacer-sync')
    const viewportContent = scrollContentNodeRef.current
    if (viewportContent) {
      // Hand the frozen height to the tail spacer before removing min-height.
      // This guard exists only for this synchronous layout transaction: it
      // keeps maxScrollTop above the captured viewport while the browser
      // recalculates the natural transcript height. reconcileLayoutChange then
      // subtracts the guard as part of the current spacer and replaces it with
      // the exact canonical spacer, so no oversized blank range is painted.
      const tailSpacer = tailSpacerRef.current
      if (!snapshot.userIntervened && tailSpacer) {
        const releaseGuard = viewportContent.getBoundingClientRect().height
        tailSpacer.style.height = `${tailSpacerHeightFor(tailSpacer) + releaseGuard}px`
      }
      viewportContent.style.minHeight = snapshot.viewportContentMinHeight
    }
    if (snapshot.userIntervened) {
      if (anchorActiveRef.current) {
        syncTailSpacerToAnchor()
      } else {
        clearTailSpacer()
      }
      if (followModeRef.current === 'bottom') {
        scrollContainerToBottom('auto')
      }
    } else {
      reconcileLayoutChange()
    }
    layoutChangeRef.current = null
    layoutChangeFinishSeenRef.current = false
    if (!snapshot.userIntervened) {
      followModeRef.current = snapshot.restoreFollowMode
      if (snapshot.restoreFollowMode !== 'paused') {
        scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
      }
    }
    recordWorkingJumpGeometry('layout-change:finish-after-restore', {
      restoredFollowMode: snapshot.userIntervened ? null : snapshot.restoreFollowMode,
    })

    const traceId = workingJumpTraceRef.current?.id
    if (!traceId) return

    let frame = 0
    const observeSettlingFrame = () => {
      if (workingJumpTraceRef.current?.id !== traceId) return
      frame += 1
      recordWorkingJumpGeometry('layout-change:settling-frame', { frame })
      if (frame < 8) {
        workingJumpSettleRafRef.current = requestAnimationFrame(observeSettlingFrame)
        return
      }
      workingJumpSettleRafRef.current = null
      workingJumpSettleTimerRef.current = window.setTimeout(() => {
        if (workingJumpTraceRef.current?.id !== traceId) return
        recordWorkingJumpGeometry('layout-change:settled-250ms')
        workingJumpTraceRef.current = null
        workingJumpSettleTimerRef.current = null
      }, 250)
    }
    workingJumpSettleRafRef.current = requestAnimationFrame(observeSettlingFrame)
  }, [
    cancelLayoutChangeRelease,
    clearTailSpacer,
    reconcileLayoutChange,
    recordWorkingJumpGeometry,
    scheduleFollow,
    scrollContainerToBottom,
    syncTailSpacerToAnchor,
  ])

  const scheduleLayoutChangeRelease = useCallback(
    (delayMs: number) => {
      cancelLayoutChangeRelease()
      layoutChangeReleaseTimerRef.current = window.setTimeout(() => {
        layoutChangeReleaseTimerRef.current = null
        finalizeLayoutChange()
      }, delayMs)
    },
    [cancelLayoutChangeRelease, finalizeLayoutChange]
  )

  const beginLayoutChange = useCallback(
    (change?: ChatScrollLayoutChange) => {
      const container = scrollContainerRef.current
      if (!container) {
        return
      }
      cancelWorkingJumpSettlement()
      if (isWorkingJumpDebugEnabled()) {
        if (workingJumpTraceRef.current) {
          recordWorkingJumpGeometry('trace:replaced-by-next-layout-change')
        }
        workingJumpTraceRef.current = {
          id: createWorkingJumpTraceId(),
          change: change ?? { source: 'unknown', action: 'unknown' },
          preservedScrollTop: container.scrollTop,
        }
        recordWorkingJumpGeometry('layout-change:begin-capture')
      }
      const containerTop = container.getBoundingClientRect().top
      const viewportContent = scrollContentNodeRef.current
      const previousSnapshot = layoutChangeRef.current
      const manualDisclosure = isManualDisclosureChange(change)
      const viewportContentMinHeight =
        previousSnapshot?.viewportContentMinHeight ?? viewportContent?.style.minHeight ?? ''

      // Overlapping disclosures share one outer layout transaction. Each new
      // transition extends the same freeze window instead of incrementing a
      // counter whose missing completion could lock the transcript forever.
      if (viewportContent) {
        const currentHeight = viewportContent.getBoundingClientRect().height
        const existingMinHeight = Number.parseFloat(viewportContent.style.minHeight)
        const frozenHeight = Math.max(
          currentHeight,
          Number.isFinite(existingMinHeight) ? existingMinHeight : 0
        )
        if (frozenHeight > 0) {
          viewportContent.style.minHeight = `${frozenHeight}px`
        }
      }
      if (!previousSnapshot) {
        const viewportAnchor = disclosureTriggerFor(change?.targetId) ?? activeMessageRef.current
        layoutChangeRef.current = {
          scrollTop: container.scrollTop,
          anchorElement: viewportAnchor,
          anchorOffset: viewportAnchor
            ? viewportAnchor.getBoundingClientRect().top - containerTop
            : null,
          followMode: followModeRef.current,
          restoreFollowMode: manualDisclosure ? 'paused' : followModeRef.current,
          viewportContentMinHeight,
          userIntervened: false,
        }
      } else if (manualDisclosure) {
        previousSnapshot.restoreFollowMode = 'paused'
      }
      layoutChangeFinishSeenRef.current = false
      followModeRef.current = 'paused'
      clearPendingFollow()
      scheduleLayoutChangeRelease(LAYOUT_CHANGE_FAILSAFE_MS)
      recordWorkingJumpGeometry('layout-change:paused')
    },
    [
      cancelWorkingJumpSettlement,
      clearPendingFollow,
      recordWorkingJumpGeometry,
      scheduleLayoutChangeRelease,
    ]
  )

  const finishLayoutChange = useCallback(() => {
    if (!layoutChangeRef.current) return
    layoutChangeFinishSeenRef.current = true
    recordWorkingJumpGeometry('layout-change:finish-scheduled')
    scheduleLayoutChangeRelease(LAYOUT_CHANGE_SETTLE_MS)
  }, [recordWorkingJumpGeometry, scheduleLayoutChangeRelease])

  const scrollTranscriptToBottom = useCallback(() => {
    followModeRef.current = 'bottom'
    // Session switch / history restore: retire the current anchor. The declarative
    // layout effect re-derives it from whatever transcript renders next.
    setAnchorActive(false)
    anchoredTurnKeyRef.current = null
    clearPendingFollow()
    clearTailSpacer()
    scrollContainerToBottom('auto')
    window.setTimeout(() => {
      scrollContainerToBottom('auto')
    }, 100)
  }, [clearPendingFollow, clearTailSpacer, scrollContainerToBottom, setAnchorActive])

  const handleContentResize = useCallback(
    (height: number) => {
      const previousHeight = contentHeightRef.current
      contentHeightRef.current = height
      if (previousHeight === null) {
        return
      }

      if (previousHeight === height) {
        return
      }

      const container = scrollContainerRef.current
      if (!container) {
        return
      }

      recordWorkingJumpGeometry('content-resize', {
        previousHeight: debugMetric(previousHeight),
        nextHeight: debugMetric(height),
        heightDelta: debugMetric(height - previousHeight),
      })

      if (followModeRef.current === 'bottom' || followModeRef.current === 'active-turn') {
        scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
        return
      }

      // Paused: keep the anchor spacer in sync (shrink as content grows, grow back
      // on collapse) so geometry stays stable without moving the user's viewport.
      // A resize is never permission to resume follow: with an anchor spacer the
      // pinned position is also the numeric max scroll position, so isAtBottom
      // would misclassify a layout change as an explicit return to the bottom.
      if (layoutChangeRef.current) {
        reconcileLayoutChange()
        if (layoutChangeFinishSeenRef.current) {
          scheduleLayoutChangeRelease(LAYOUT_CHANGE_SETTLE_MS)
        }
      } else {
        syncTailSpacerToAnchor()
      }
      recordWorkingJumpGeometry('content-resize:after-spacer-sync')
    },
    [
      reconcileLayoutChange,
      recordWorkingJumpGeometry,
      scheduleFollow,
      scheduleLayoutChangeRelease,
      syncTailSpacerToAnchor,
    ]
  )

  const scrollContentRef = useCallback<RefCallback<HTMLDivElement>>(
    (node) => {
      resizeObserverRef.current?.disconnect()
      resizeObserverRef.current = null
      contentHeightRef.current = null

      if (!node || typeof ResizeObserver === 'undefined') {
        return
      }

      contentHeightRef.current = node.getBoundingClientRect().height
      const observer = new ResizeObserver(([entry]) => {
        if (!entry) {
          return
        }
        const blockSize = observedBlockSize(entry)
        if (isAppSidebarResizing()) {
          pendingContentHeightRef.current = blockSize
          return
        }
        handleContentResize(blockSize)
      })
      // The composer reserve is padding on this element. Content-box
      // observation misses its processing -> idle change and leaves the tail
      // spacer one composer gap short, so the browser clamps the active turn.
      observer.observe(node, { box: 'border-box' })
      resizeObserverRef.current = observer
    },
    [handleContentResize]
  )

  const scrollViewportContentRef = useCallback<RefCallback<HTMLDivElement>>((node) => {
    scrollContentNodeRef.current = node
  }, [])

  useEffect(() => {
    const reconcileAfterSidebarResize = () => {
      const pendingHeight = pendingContentHeightRef.current
      pendingContentHeightRef.current = null
      if (pendingHeight == null) {
        return
      }
      handleContentResize(pendingHeight)
    }
    window.addEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileAfterSidebarResize)
    return () =>
      window.removeEventListener(APP_SIDEBAR_RESIZE_END_EVENT, reconcileAfterSidebarResize)
  }, [handleContentResize])

  /**
   * Follow transcript updates while sticky mode is active; ResizeObserver covers
   * non-state layout changes. The anchor itself is derived declaratively from the
   * transcript here (assistant-ui-style): a new user turn id activates the anchor
   * even when isProcessing transitions were missed (refresh mid-run, approval
   * pause/resume), and a restored session re-establishes the anchor scroll bound
   * for its last turn without forcing a pin scroll.
   */
  useLayoutEffect(() => {
    void transcriptLayoutSignature

    const latestTurn = latestUserTurnFor(chatHistory)
    if (latestTurn && latestTurn.key !== anchoredTurnKeyRef.current) {
      anchoredTurnKeyRef.current = latestTurn.key
      setAnchorActive(true)
      if (latestTurn.inFlight) {
        followModeRef.current = 'active-turn'
      } else if (followModeRef.current === 'paused') {
        followModeRef.current = 'bottom'
      }
    }

    if (followModeRef.current === 'paused') {
      // An interactive disclosure owns the spacer until its height animation
      // settles. Re-running the canonical anchor calculation in this same
      // layout commit removes the collapse reservation before the first frame,
      // so Chromium briefly scrolls the transcript upward and we only correct
      // it in the following ResizeObserver callback.
      if (layoutChangeRef.current) {
        reconcileLayoutChange()
        return
      }
      // No auto-scroll while the user reads, but keep the anchor bound intact.
      syncTailSpacerToAnchor()
      return
    }

    scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
  }, [
    transcriptLayoutSignature,
    chatHistory,
    scheduleFollow,
    setAnchorActive,
    syncTailSpacerToAnchor,
    reconcileLayoutChange,
  ])
  // NOTE: `isProcessing` omitted from deps — it only caused extra layout passes when the stream
  // flipped to idle while the transcript signature also updated a moment later (duplicate follow).

  useEffect(
    () => () => {
      clearPendingFollow()
      cancelWorkingJumpSettlement()
      cancelLayoutChangeRelease()
      workingJumpTraceRef.current = null
      const snapshot = layoutChangeRef.current
      const viewportContent = scrollContentNodeRef.current
      if (snapshot && viewportContent) {
        viewportContent.style.minHeight = snapshot.viewportContentMinHeight
      }
      layoutChangeFinishSeenRef.current = false
      layoutChangeRef.current = null
      resizeObserverRef.current?.disconnect()
      resizeObserverRef.current = null
    },
    [cancelLayoutChangeRelease, cancelWorkingJumpSettlement, clearPendingFollow]
  )

  return {
    activeMessageRef,
    scrollContainerRef,
    scrollViewportContentRef,
    scrollContentRef,
    messagesEndRef,
    tailSpacerRef,
    handleScroll,
    handleUserScrollIntent: markUserScrollIntent,
    beginLayoutChange,
    finishLayoutChange,
    requestScrollToActiveMessage,
    scrollTranscriptToBottom,
  }
}
