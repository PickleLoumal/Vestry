import { AppleLogoIcon } from '@/components/common/appleLogoIcon'
import {
  BookOpen02Icon,
  Notification03Icon,
  Calendar03Icon,
  CreditCardChangeIcon,
  DashboardSpeed01Icon,
  Home03Icon,
  Layers01Icon,
  PencilEdit02Icon,
  Target02Icon,
  TransactionIcon,
  WalletCardsIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'

type WorkspaceTabIcon = IconSvgElement

export type WorkspaceTab = {
  chatSessionId?: string
  href: string
  icon: WorkspaceTabIcon
  id: string
  label: string
}

export type WorkspaceTabsState = {
  activeTabId: string
  tabs: WorkspaceTab[]
}

export type WorkspaceTabsAction =
  | { type: 'locationChanged'; href: string; tabId?: string }
  | { type: 'tabCreated'; tab: WorkspaceTab }
  | { type: 'tabSelected'; tabId: string }
  | { type: 'tabClosed'; tabId: string; nextActiveTabId: string; fallback?: WorkspaceTab }
  | { type: 'activeChatBound'; sessionId: string }
  | { type: 'chatTitled'; sessionId: string; title: string }

type WorkspaceRoutePresentation = {
  icon: WorkspaceTabIcon
  label: string
  matches: (pathname: string) => boolean
}

const WORKSPACE_ROUTE_PRESENTATIONS: WorkspaceRoutePresentation[] = [
  { label: 'Mobile', icon: AppleLogoIcon, matches: (path) => path === '/mobile' },
  { label: 'Notifications', icon: Notification03Icon, matches: (path) => path === '/notifications' },
  { label: 'Overview', icon: Home03Icon, matches: (path) => path.startsWith('/quant') },
  {
    label: 'Transactions',
    icon: TransactionIcon,
    matches: (path) => path.startsWith('/transactions'),
  },
  { label: 'Accounts', icon: WalletCardsIcon, matches: (path) => path.startsWith('/accounts') },
  { label: 'Categories', icon: Layers01Icon, matches: (path) => path.startsWith('/categories') },
  {
    label: 'Budgeting',
    icon: DashboardSpeed01Icon,
    matches: (path) => path.startsWith('/budgeting'),
  },
  { label: 'Goals', icon: Target02Icon, matches: (path) => path.startsWith('/goals') },
  {
    label: 'Subscriptions',
    icon: Calendar03Icon,
    matches: (path) => path.startsWith('/subscriptions'),
  },
  {
    label: 'Installments',
    icon: CreditCardChangeIcon,
    matches: (path) => path.startsWith('/installments'),
  },
  {
    label: 'Automations',
    icon: WorkflowCircle06Icon,
    matches: (path) => path.startsWith('/automations'),
  },
  {
    label: 'Memory',
    icon: BookOpen02Icon,
    matches: (path) => path === '/memory',
  },
]

function normalizedHref(url: URL): string {
  return `${url.pathname}${url.search}${url.hash}`
}

export function workspaceChatHref(sessionId: string, fresh = false): string {
  const query = new URLSearchParams({ session: sessionId })
  if (fresh) query.set('fresh', '1')
  return `/chat?${query.toString()}`
}

export function workspaceChatSessionId(href: string): string | undefined {
  const url = new URL(href, 'https://vestry.local')
  if (url.pathname !== '/chat') return undefined
  return url.searchParams.get('session')?.trim() || undefined
}

export function resolveWorkspaceTab(href: string): Omit<WorkspaceTab, 'id'> {
  const url = new URL(href, 'https://vestry.local')
  const chatSessionId = workspaceChatSessionId(href)
  if (url.pathname === '/chat') {
    return {
      chatSessionId,
      href: normalizedHref(url),
      icon: PencilEdit02Icon,
      label: url.searchParams.get('fresh') === '1' ? 'New chat' : 'Ask Vestry',
    }
  }

  const presentation = WORKSPACE_ROUTE_PRESENTATIONS.find((item) => item.matches(url.pathname))
  return {
    href: normalizedHref(url),
    icon: presentation?.icon ?? Home03Icon,
    label: presentation?.label ?? 'Vestry',
  }
}

export function createWorkspaceTab(id: string, href: string): WorkspaceTab {
  return { id, ...resolveWorkspaceTab(href) }
}

export function createChatWorkspaceTab(id: string, sessionId: string, label: string): WorkspaceTab {
  return {
    id,
    chatSessionId: sessionId,
    href: workspaceChatHref(sessionId, true),
    icon: PencilEdit02Icon,
    label,
  }
}

export function initializeWorkspaceTabs(id: string, href: string): WorkspaceTabsState {
  return { activeTabId: id, tabs: [createWorkspaceTab(id, href)] }
}

function replaceTabFromLocation(tab: WorkspaceTab, href: string): WorkspaceTab {
  const next = resolveWorkspaceTab(href)
  const sameChat = tab.chatSessionId !== undefined && tab.chatSessionId === next.chatSessionId
  return {
    ...tab,
    ...next,
    chatSessionId: next.chatSessionId,
    label: sameChat ? tab.label : next.label,
  }
}

export function workspaceTabsReducer(
  state: WorkspaceTabsState,
  action: WorkspaceTabsAction
): WorkspaceTabsState {
  switch (action.type) {
    case 'locationChanged': {
      if (action.tabId && !state.tabs.some((tab) => tab.id === action.tabId)) {
        const tab = createWorkspaceTab(action.tabId, action.href)
        return { activeTabId: tab.id, tabs: [...state.tabs, tab] }
      }
      const targetTabId =
        action.tabId && state.tabs.some((tab) => tab.id === action.tabId)
          ? action.tabId
          : state.activeTabId
      return {
        activeTabId: targetTabId,
        tabs: state.tabs.map((tab) =>
          tab.id === targetTabId ? replaceTabFromLocation(tab, action.href) : tab
        ),
      }
    }
    case 'tabCreated':
      return {
        activeTabId: action.tab.id,
        tabs: [...state.tabs, action.tab],
      }
    case 'tabSelected':
      return { ...state, activeTabId: action.tabId }
    case 'tabClosed':
      return {
        activeTabId: action.nextActiveTabId,
        tabs: action.fallback
          ? [action.fallback]
          : state.tabs.filter((tab) => tab.id !== action.tabId),
      }
    case 'activeChatBound': {
      const canonicalHref = workspaceChatHref(action.sessionId)
      return {
        ...state,
        tabs: state.tabs.map((tab) =>
          tab.id === state.activeTabId
            ? { ...tab, chatSessionId: action.sessionId, href: canonicalHref }
            : tab
        ),
      }
    }
    case 'chatTitled': {
      const title = action.title.trim()
      if (!title) return state
      return {
        ...state,
        tabs: state.tabs.map((tab) =>
          tab.chatSessionId === action.sessionId ? { ...tab, label: title } : tab
        ),
      }
    }
  }
}

export function nextTabAfterClose(
  tabs: readonly WorkspaceTab[],
  closingTabId: string
): WorkspaceTab | undefined {
  const closingIndex = tabs.findIndex((tab) => tab.id === closingTabId)
  if (closingIndex < 0) return undefined
  return tabs[closingIndex + 1] ?? tabs[closingIndex - 1]
}

export function nextUntitledChatLabel(tabs: readonly WorkspaceTab[]): string {
  const count = tabs.filter((tab) => /^New chat(?: \d+)?$/.test(tab.label)).length
  return count === 0 ? 'New chat' : `New chat ${count + 1}`
}
