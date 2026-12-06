import { useNavigationState } from './NavigationState'
import { useCallback, useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router'
import {
  type WorkspaceTab,
  createChatWorkspaceTab,
  initializeWorkspaceTabs,
  nextTabAfterClose,
  nextUntitledChatLabel,
  workspaceTabsReducer,
} from './workspaceTabs'

const WORKSPACE_TAB_LOCATION_KEY = 'workspaceTabId'

function nextTabId(): string {
  return `tab-${crypto.randomUUID()}`
}

function locationWorkspaceTabId(state: unknown): string | undefined {
  if (!state || typeof state !== 'object') return undefined
  const value = (state as Record<string, unknown>)[WORKSPACE_TAB_LOCATION_KEY]
  return typeof value === 'string' ? value : undefined
}

function workspaceNavigationState(tabId: string) {
  return { [WORKSPACE_TAB_LOCATION_KEY]: tabId }
}

export function useWorkspaceTabs(chatSessionId?: string) {
  const location = useLocation()
  const navigate = useNavigate()
  const currentHref = `${location.pathname}${location.search}${location.hash}`
  const [state, setState] = useNavigationState('workspaceTabs', () =>
    initializeWorkspaceTabs(nextTabId(), currentHref)
  )

  const dispatch = useCallback(
    (action: Parameters<typeof workspaceTabsReducer>[1]) => {
      setState((current) => workspaceTabsReducer(current, action))
    },
    [setState]
  )

  useEffect(() => {
    dispatch({
      type: 'locationChanged',
      href: currentHref,
      locationState: location.state,
      tabId: locationWorkspaceTabId(location.state),
    })
  }, [currentHref, location.state, dispatch])

  useEffect(() => {
    if (location.pathname !== '/chat' || !chatSessionId) return
    dispatch({ type: 'activeChatBound', sessionId: chatSessionId })
  }, [chatSessionId, location.pathname, dispatch])

  const selectTab = useCallback(
    (tab: WorkspaceTab) => {
      dispatch({ type: 'tabSelected', tabId: tab.id })
      navigate(tab.href, { state: workspaceNavigationState(tab.id) })
    },
    [navigate, dispatch]
  )

  const createTab = useCallback(() => {
    const tab = createChatWorkspaceTab(
      nextTabId(),
      crypto.randomUUID(),
      nextUntitledChatLabel(state.tabs)
    )
    dispatch({ type: 'tabCreated', tab })
    navigate(tab.href, { state: workspaceNavigationState(tab.id) })
    return tab.id
  }, [navigate, state.tabs, dispatch])

  const closeTab = useCallback(
    (tab: WorkspaceTab) => {
      if (state.tabs.length === 1) {
        const fallback = createChatWorkspaceTab(nextTabId(), crypto.randomUUID(), 'New chat')
        dispatch({
          type: 'tabClosed',
          tabId: tab.id,
          nextActiveTabId: fallback.id,
          fallback,
        })
        navigate(fallback.href, {
          replace: true,
          state: workspaceNavigationState(fallback.id),
        })
        return fallback.id
      }

      if (tab.id !== state.activeTabId) {
        dispatch({
          type: 'tabClosed',
          tabId: tab.id,
          nextActiveTabId: state.activeTabId,
        })
        return state.activeTabId
      }

      const nextTab = nextTabAfterClose(state.tabs, tab.id)
      if (!nextTab) return state.activeTabId
      dispatch({
        type: 'tabClosed',
        tabId: tab.id,
        nextActiveTabId: nextTab.id,
      })
      navigate(nextTab.href, {
        replace: true,
        state: workspaceNavigationState(nextTab.id),
      })
      return nextTab.id
    },
    [navigate, state.activeTabId, state.tabs, dispatch]
  )

  const titleChatSession = useCallback(
    (sessionId: string, title: string) => {
      dispatch({ type: 'chatTitled', sessionId, title })
    },
    [dispatch]
  )

  return {
    activeTabId: state.activeTabId,
    tabs: state.tabs,
    closeTab,
    createTab,
    selectTab,
    titleChatSession,
  }
}
