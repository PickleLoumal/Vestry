import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

export interface ChatScrollLayoutCoordinator {
  beginLayoutChange: (change?: ChatScrollLayoutChange) => void
  finishLayoutChange: () => void
}

export interface ChatScrollLayoutChange {
  source: 'working' | 'tool-row' | 'timeline-group' | 'thinking-row' | 'unknown'
  action: 'expand' | 'collapse' | 'auto-expand' | 'auto-collapse' | 'unknown'
  targetId?: string
  label?: string
  timelineKind?: string
}

const NOOP_COORDINATOR: ChatScrollLayoutCoordinator = {
  beginLayoutChange: () => undefined,
  finishLayoutChange: () => undefined,
}

const ChatScrollLayoutContext = createContext<ChatScrollLayoutCoordinator>(NOOP_COORDINATOR)

export const ChatScrollLayoutProvider = ({
  coordinator,
  children,
}: {
  coordinator: ChatScrollLayoutCoordinator
  children: ReactNode
}) => (
  <ChatScrollLayoutContext.Provider value={coordinator}>
    {children}
  </ChatScrollLayoutContext.Provider>
)

/**
 * Coordinates an animated internal expand/collapse with the transcript's
 * single scroll owner. The layout change remains open until the disclosure's
 * height animation actually completes; finishing at the React state commit
 * races the remaining animation frames and produces a second scroll jump.
 */
export const useChatScrollLayoutChange = () => {
  const coordinator = useContext(ChatScrollLayoutContext)
  const pendingRef = useRef(false)

  const beginLayoutChange = useCallback(
    (change?: ChatScrollLayoutChange) => {
      if (!pendingRef.current) {
        pendingRef.current = true
        coordinator.beginLayoutChange(change)
      }
    },
    [coordinator]
  )

  const finishLayoutChange = useCallback(() => {
    if (!pendingRef.current) return
    pendingRef.current = false
    coordinator.finishLayoutChange()
  }, [coordinator])

  useEffect(
    () => () => {
      if (pendingRef.current) {
        pendingRef.current = false
        coordinator.finishLayoutChange()
      }
    },
    [coordinator]
  )

  return useMemo(
    () => ({ beginLayoutChange, finishLayoutChange }),
    [beginLayoutChange, finishLayoutChange]
  )
}

/**
 * Owns a disclosure whose default open state changes with streamed runtime
 * data. A derived `open={running}` prop changes DOM height without giving the
 * transcript a chance to preserve its scroll range. This hook turns both
 * automatic lifecycle changes and explicit clicks into the same coordinated
 * state transition.
 */
export const useCoordinatedDisclosure = ({
  autoExpanded,
  source,
  targetId,
  label,
  timelineKind,
}: {
  autoExpanded: boolean
  source: ChatScrollLayoutChange['source']
  targetId: string
  label: string
  timelineKind?: string
}) => {
  const layoutChange = useChatScrollLayoutChange()
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null)
  const [expanded, setExpanded] = useState(autoExpanded)
  const desiredExpanded = userExpanded ?? autoExpanded

  const beginTransition = useCallback(
    (nextExpanded: boolean, automatic: boolean) => {
      layoutChange.beginLayoutChange({
        source,
        action: automatic
          ? nextExpanded
            ? 'auto-expand'
            : 'auto-collapse'
          : nextExpanded
            ? 'expand'
            : 'collapse',
        targetId,
        label,
        timelineKind,
      })
    },
    [label, layoutChange, source, targetId, timelineKind]
  )

  useLayoutEffect(() => {
    if (expanded === desiredExpanded) return
    beginTransition(desiredExpanded, true)
    setExpanded(desiredExpanded)
  }, [beginTransition, desiredExpanded, expanded])

  const toggle = useCallback(() => {
    const nextExpanded = !expanded
    beginTransition(nextExpanded, false)
    setUserExpanded(nextExpanded)
    setExpanded(nextExpanded)
  }, [beginTransition, expanded])

  const clearClosedUserOverride = useCallback(() => {
    setUserExpanded((current) => (current === true ? current : null))
  }, [])

  return useMemo(
    () => ({
      expanded,
      toggle,
      finishLayoutChange: layoutChange.finishLayoutChange,
      clearClosedUserOverride,
    }),
    [clearClosedUserOverride, expanded, layoutChange.finishLayoutChange, toggle]
  )
}
