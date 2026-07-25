import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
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
 * Coordinates an internal expand/collapse with the transcript's single scroll
 * owner. The target value prevents an automatic collapse scheduled in a layout
 * effect from being reconciled one render too early.
 */
export const useChatScrollLayoutChange = (committedValue: boolean) => {
  const coordinator = useContext(ChatScrollLayoutContext)
  const pendingTargetRef = useRef<boolean | null>(null)

  const prepareLayoutChange = useCallback(
    (targetValue: boolean) => {
      pendingTargetRef.current = targetValue
      coordinator.beginLayoutChange()
    },
    [coordinator]
  )

  useLayoutEffect(() => {
    if (pendingTargetRef.current !== committedValue) {
      return
    }
    pendingTargetRef.current = null
    coordinator.finishLayoutChange()
  }, [committedValue, coordinator])

  useEffect(
    () => () => {
      if (pendingTargetRef.current !== null) {
        pendingTargetRef.current = null
        coordinator.finishLayoutChange()
      }
    },
    [coordinator]
  )

  return prepareLayoutChange
}
