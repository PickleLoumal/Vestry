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

interface LayoutChangeSnapshot {
  scrollTop: number
  /** The disclosure trigger whose visual position owns this transaction. */
  anchorElement: HTMLElement | null
  anchorOffset: number | null
  /** Scroll owner that was active when the transition started. */
  followMode: FollowMode
  /** Manual disclosure changes leave reading position paused. */
  restoreFollowMode: FollowMode
  /** Manual disclosures keep their trigger in place after the animation. */
  preserveViewportAfterChange: boolean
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

const isDirectUserScrollIntent = (intent?: ScrollIntent) =>
  intent?.type === 'wheel' || intent?.type === 'touchmove' || intent?.type === 'pointerdown'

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
   * True once a user turn has been anchored ("pinned near top"). While active,
   * the viewport owns a stable CSS scroll-range floor. The tail spacer remains
   * only as a fallback when the viewport ref is unavailable and as a temporary
   * shield during explicit disclosure transactions.
   */
  const anchorActiveRef = useRef(false)
  /** Id of the user turn the anchor currently belongs to (null = derive on next render). */
  const anchoredTurnKeyRef = useRef<string | null>(null)
  const pendingFollowRaf = useRef<number | null>(null)
  const lastUserScrollIntent = useRef(0)
  const lastScrollIntentRef = useRef<ScrollIntent | null>(null)
  const lastObservedScrollTopRef = useRef<number | null>(null)
  const layoutChangeRef = useRef<LayoutChangeSnapshot | null>(null)
  const layoutChangeReleaseTimerRef = useRef<number | null>(null)
  const contentHeightRef = useRef<number | null>(null)
  const pendingContentHeightRef = useRef<number | null>(null)
  /** Stable CSS scroll-range floor for the active user turn. */
  const anchorRangeFloorRef = useRef(0)
  // The transcript reducer replaces changed messages and preserves the others.
  // Keep the same layout signature, without rescanning every historical timeline.
  const messageSignatures = useRef(new WeakMap<object, string>())
  const transcriptLayoutSignature = useMemo(
    () =>
      chatHistory
        .map((message) => {
          if (!message || typeof message !== 'object') return messageLayoutSignature(message)
          const cached = messageSignatures.current.get(message)
          if (cached !== undefined) return cached
          const signature = messageLayoutSignature(message)
          messageSignatures.current.set(message, signature)
          return signature
        })
        .join('|'),
    [chatHistory]
  )

  const clearAnchorScrollRange = useCallback(() => {
    if (tailSpacerRef.current) {
      tailSpacerRef.current.style.height = '0px'
    }
    anchorRangeFloorRef.current = 0
    if (scrollContentNodeRef.current) {
      scrollContentNodeRef.current.style.minHeight = ''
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
      lastObservedScrollTopRef.current = top
      container.scrollTo({ top, behavior })
    },
    []
  )

  const restoreLayoutChangeViewport = useCallback(
    (container: HTMLElement, snapshot: LayoutChangeSnapshot) => {
      const currentAnchorOffset = viewportOffsetFor(container, snapshot.anchorElement)
      const targetTop =
        snapshot.anchorOffset !== null && currentAnchorOffset !== null
          ? container.scrollTop + currentAnchorOffset - snapshot.anchorOffset
          : snapshot.scrollTop
      const finalTop = Math.max(0, targetTop)

      lastObservedScrollTopRef.current = finalTop
      // Direct assignment is intentional: this is geometric correction, not a
      // navigation scroll, and must not enqueue or inherit smooth scrolling.
      container.scrollTop = finalTop
    },
    []
  )

  const setAnchorActive = useCallback((active: boolean) => {
    anchorActiveRef.current = active
  }, [])

  /** Establish the one scroll-range invariant that keeps the active turn reachable. */
  const applyAnchorScrollRange = useCallback(
    (container: HTMLElement, activeMessage: HTMLElement) => {
      const tailSpacer = tailSpacerRef.current
      const geometry = computeAnchorScrollGeometry(container, activeMessage, tailSpacer)
      const viewportContent = scrollContentNodeRef.current
      if (viewportContent) {
        // Keep the active turn reachable with one browser-owned layout invariant.
        // A JS-sized tail that shrinks on every ResizeObserver delivery makes the
        // active turn the exact numeric max scroll point. Any transient runtime
        // row replacement then clamps scrollTop before JS can grow the tail back,
        // producing the visible down-jump / next-frame correction loop.
        //
        // min-height is resolved atomically with the streamed DOM change. Content
        // can grow, group, or briefly shrink without collapsing the scroll range,
        // and scrollTo sees the real range before it targets the user-message pin.
        const anchorFloor = geometry.targetTop + container.clientHeight
        anchorRangeFloorRef.current = anchorFloor
        const currentMinHeight = Number.parseFloat(viewportContent.style.minHeight)
        const transactionFloor =
          layoutChangeRef.current && Number.isFinite(currentMinHeight) ? currentMinHeight : 0
        viewportContent.style.minHeight = `${Math.max(anchorFloor, transactionFloor)}px`
        if (tailSpacer) {
          tailSpacer.style.height = '0px'
        }
        return {
          ...geometry,
          requiredTailSpacerHeight: 0,
          effectiveMaxScrollTop: maxScrollTopFor(container),
        }
      }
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

  /** Keep the active-turn scroll range consistent without moving the viewport. */
  const syncAnchorScrollRange = useCallback(() => {
    if (!anchorActiveRef.current) {
      return
    }

    const container = scrollContainerRef.current
    const activeMessage = activeMessageRef.current
    if (!container || !activeMessage) {
      return
    }

    applyAnchorScrollRange(container, activeMessage)
  }, [applyAnchorScrollRange])

  const scrollContainerToBottom = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      if (!container) {
        return false
      }

      syncAnchorScrollRange()
      scrollContainerTo(container, maxScrollTopFor(container), behavior)
      return true
    },
    [scrollContainerTo, syncAnchorScrollRange]
  )

  const scrollActiveTurnIntoView = useCallback(
    (behavior: ScrollBehavior): boolean => {
      const container = scrollContainerRef.current
      const activeMessage = activeMessageRef.current
      if (!container || !activeMessage) {
        return false
      }

      setAnchorActive(true)
      const { targetTop, effectiveMaxScrollTop } = applyAnchorScrollRange(container, activeMessage)
      const finalTop = Math.min(targetTop, effectiveMaxScrollTop)
      // Only issue a scroll when actually drifted — re-issuing scrollTo on every
      // streamed chunk/layout pass fought user input and caused visible jitter.
      if (Math.abs(container.scrollTop - finalTop) > FOLLOW_SCROLL_EPSILON_PX) {
        scrollContainerTo(container, finalTop, behavior)
      }
      return true
    },
    [applyAnchorScrollRange, scrollContainerTo, setAnchorActive]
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

  const markUserScrollIntent = useCallback(
    (intent?: ScrollIntent) => {
      lastUserScrollIntent.current = Date.now()
      lastScrollIntentRef.current = intent ?? null
      const layoutChange = layoutChangeRef.current
      if (isDirectUserScrollIntent(intent)) {
        // Ownership changes on intent, before Chromium emits the first scroll
        // event. Waiting for scrollTop to leave the bottom tolerance lets a
        // streaming resize pull scrollbar dragging back to the active pin.
        if (layoutChange) {
          layoutChange.userIntervened = true
        }
        followModeRef.current = 'paused'
        clearPendingFollow()
      }
      if (lastObservedScrollTopRef.current === null) {
        lastObservedScrollTopRef.current = scrollContainerRef.current?.scrollTop ?? null
      }
    },
    [clearPendingFollow]
  )

  const acceptUserScrollPosition = useCallback(
    (container: HTMLElement) => {
      const previousScrollTop = lastObservedScrollTopRef.current
      const movingTowardBottom =
        previousScrollTop !== null &&
        container.scrollTop - previousScrollTop > FOLLOW_SCROLL_EPSILON_PX
      lastObservedScrollTopRef.current = container.scrollTop

      // The active range floor can make the user-message pin the numeric max
      // scroll position. It is not the transcript's semantic bottom. During a
      // disclosure transaction the public follow mode is paused, so consult the
      // captured owner as well.
      const effectiveFollowMode = layoutChangeRef.current?.followMode ?? followModeRef.current
      const hasSyntheticAnchorBottom =
        anchorActiveRef.current &&
        (tailSpacerHeightFor(tailSpacerRef.current) > FOLLOW_SCROLL_EPSILON_PX ||
          (anchorRangeFloorRef.current > 0 &&
            container.scrollHeight <= anchorRangeFloorRef.current + FOLLOW_SCROLL_EPSILON_PX))
      if (effectiveFollowMode === 'active-turn') {
        const intentType = lastScrollIntentRef.current?.type
        const hasNativeScrollIntent =
          intentType === 'wheel' || intentType === 'touchmove' || intentType === 'pointerdown'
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
      // message anchor. Only the real transcript bottom can transfer ownership.
      if (!hasSyntheticAnchorBottom && movingTowardBottom && isAtBottom(container)) {
        setAnchorActive(false)
        clearAnchorScrollRange()
        followModeRef.current = 'bottom'
        scrollContainerToBottom('auto')
        return
      }

      followModeRef.current = 'paused'
      clearPendingFollow()
    },
    [clearAnchorScrollRange, clearPendingFollow, scrollContainerToBottom, setAnchorActive]
  )

  const handleScroll = useCallback(() => {
    const container = scrollContainerRef.current
    if (!container) {
      return
    }

    const hasRecentUserIntent =
      Date.now() - lastUserScrollIntent.current < USER_SCROLL_INTENT_WINDOW_MS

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
    acceptUserScrollPosition(container)
  }, [acceptUserScrollPosition])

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
    if (snapshot.userIntervened || !snapshot.preserveViewportAfterChange) {
      // An automatic collapse retires its old height. Keeping the captured
      // scroll offset reachable here would turn removed work into blank space.
      layoutChangeRef.current = null
      if (anchorActiveRef.current) {
        syncAnchorScrollRange()
      } else {
        clearAnchorScrollRange()
      }
      if (followModeRef.current === 'bottom') {
        scrollContainerToBottom('auto')
      }
    } else {
      reconcileLayoutChange()
    }
    layoutChangeRef.current = null
    if (!snapshot.userIntervened) {
      followModeRef.current = snapshot.restoreFollowMode
      if (snapshot.restoreFollowMode !== 'paused') {
        scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
      }
    }
  }, [
    cancelLayoutChangeRelease,
    clearAnchorScrollRange,
    reconcileLayoutChange,
    scheduleFollow,
    scrollContainerToBottom,
    syncAnchorScrollRange,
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
          preserveViewportAfterChange: !change || change.action === 'unknown' || manualDisclosure,
          viewportContentMinHeight,
          userIntervened: false,
        }
      } else if (manualDisclosure) {
        previousSnapshot.restoreFollowMode = 'paused'
        previousSnapshot.preserveViewportAfterChange = true
      }
      followModeRef.current = 'paused'
      clearPendingFollow()
      scheduleLayoutChangeRelease(LAYOUT_CHANGE_FAILSAFE_MS)
    },
    [clearPendingFollow, scheduleLayoutChangeRelease]
  )

  const finishLayoutChange = useCallback(() => {
    if (!layoutChangeRef.current) return
    // Coalesce disclosure completions only. Answer reveal resizes must not
    // extend this window and retain the expanded Working height indefinitely.
    scheduleLayoutChangeRelease(LAYOUT_CHANGE_SETTLE_MS)
  }, [scheduleLayoutChangeRelease])

  const scrollTranscriptToBottom = useCallback(() => {
    followModeRef.current = 'bottom'
    // Session switch / history restore: retire the current anchor. The declarative
    // layout effect re-derives it from whatever transcript renders next.
    setAnchorActive(false)
    anchoredTurnKeyRef.current = null
    clearPendingFollow()
    clearAnchorScrollRange()
    scrollContainerToBottom('auto')
    window.setTimeout(() => {
      scrollContainerToBottom('auto')
    }, 100)
  }, [clearAnchorScrollRange, clearPendingFollow, scrollContainerToBottom, setAnchorActive])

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

      if (followModeRef.current === 'bottom' || followModeRef.current === 'active-turn') {
        scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
        return
      }

      // Paused: retain the active range without moving the user's viewport. A
      // resize is never permission to resume follow; the pinned position can be
      // the numeric max without being the semantic transcript bottom.
      if (layoutChangeRef.current) {
        reconcileLayoutChange()
      } else {
        syncAnchorScrollRange()
      }
    },
    [reconcileLayoutChange, scheduleFollow, syncAnchorScrollRange]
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
      syncAnchorScrollRange()
      return
    }

    scheduleFollow('auto', FOLLOW_RETRY_FRAMES)
  }, [
    transcriptLayoutSignature,
    chatHistory,
    scheduleFollow,
    setAnchorActive,
    syncAnchorScrollRange,
    reconcileLayoutChange,
  ])
  // NOTE: `isProcessing` omitted from deps — it only caused extra layout passes when the stream
  // flipped to idle while the transcript signature also updated a moment later (duplicate follow).

  useEffect(
    () => () => {
      clearPendingFollow()
      cancelLayoutChangeRelease()
      const snapshot = layoutChangeRef.current
      const viewportContent = scrollContentNodeRef.current
      if (snapshot && viewportContent) {
        viewportContent.style.minHeight = snapshot.viewportContentMinHeight
      }
      layoutChangeRef.current = null
      resizeObserverRef.current?.disconnect()
      resizeObserverRef.current = null
    },
    [cancelLayoutChangeRelease, clearPendingFollow]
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
