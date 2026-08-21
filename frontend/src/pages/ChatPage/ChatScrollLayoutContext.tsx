import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
} from 'react'

export interface ChatScrollLayoutCoordinator {
  beginLayoutChange: () => void
  finishLayoutChange: () => void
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

  const beginLayoutChange = useCallback(() => {
    if (!pendingRef.current) {
      pendingRef.current = true
      coordinator.beginLayoutChange()
    }
  }, [coordinator])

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
