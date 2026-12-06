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
  finishLayoutChange: (targetId?: string) => void
}

export interface ChatScrollLayoutChange {
  source: 'working' | 'tool-row' | 'timeline-group' | 'unknown'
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
  const pendingRef = useRef<ChatScrollLayoutChange | null>(null)

  const beginLayoutChange = useCallback(
    (change?: ChatScrollLayoutChange) => {
      pendingRef.current = change ?? { source: 'unknown', action: 'unknown' }
      coordinator.beginLayoutChange(change)
    },
    [coordinator]
  )

  const finishLayoutChange = useCallback(() => {
    if (!pendingRef.current) return
    const { targetId } = pendingRef.current
    pendingRef.current = null
    coordinator.finishLayoutChange(targetId)
  }, [coordinator])

  useEffect(
    () => () => {
      if (pendingRef.current) {
        const { targetId } = pendingRef.current
        pendingRef.current = null
        coordinator.finishLayoutChange(targetId)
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
    setUserExpanded(current => current === false ? null : current)
  }, [])

  return useMemo(
    () => ({
      expanded,
      userExpanded,
      toggle,
      finishLayoutChange: layoutChange.finishLayoutChange,
      clearClosedUserOverride,
    }),
    [clearClosedUserOverride, expanded, layoutChange.finishLayoutChange, toggle, userExpanded]
  )
}
