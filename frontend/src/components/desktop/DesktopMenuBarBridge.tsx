import { useTransactionsList } from '@/components/transactions/api'
import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import type { SessionSummary } from '@/shared/api/generated/model'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { createDesktopMenuBarSnapshot } from './desktopMenuBarSnapshot'

const PENDING_TITLE_POLL_INTERVAL_MS = 2000
const EMPTY_MENU_BAR_SNAPSHOT = {
  budget: null,
  recentChats: null,
  recentTransactions: null,
} as const

function DesktopMenuBarBridgeActive() {
  const desktopApi = window.vestryDesktop
  const timezone = useProfileTimezone()
  const asOfDate = useLocalDateKey(timezone)
  const month = asOfDate.slice(0, 7)
  const budgetQuery = useBudgetPlan(month, { asOfDate })
  const transactionsQuery = useTransactionsList({ page: 1, limit: 3 })
  const sessionsQuery = useQuery({
    queryKey: ['/agents/sessions', 'menu-bar', 8],
    queryFn: ({ signal }) => customFetch<SessionSummary[]>('/agents/sessions?limit=8', {}, signal),
  })
  const refetchSessions = sessionsQuery.refetch
  const hasPendingTitle = sessionsQuery.data?.some((session) => session.title_status === 'pending')

  const snapshot = useMemo(
    () =>
      createDesktopMenuBarSnapshot({
        budgetResult: budgetQuery.data,
        budgetFailed: budgetQuery.isError,
        sessions: sessionsQuery.data,
        sessionsFailed: sessionsQuery.isError,
        transactions: transactionsQuery.data?.transactions,
        transactionsFailed: transactionsQuery.isError,
      }),
    [
      budgetQuery.data,
      budgetQuery.isError,
      sessionsQuery.data,
      sessionsQuery.isError,
      transactionsQuery.data,
      transactionsQuery.isError,
    ]
  )

  useEffect(() => {
    const refreshSessions = () => {
      void refetchSessions()
    }
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refreshSessions)
    return () => {
      window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refreshSessions)
    }
  }, [refetchSessions])

  useEffect(() => {
    if (!hasPendingTitle) return
    const interval = window.setInterval(() => {
      void refetchSessions()
    }, PENDING_TITLE_POLL_INTERVAL_MS)
    return () => window.clearInterval(interval)
  }, [hasPendingTitle, refetchSessions])

  useEffect(() => {
    void desktopApi?.updateMenuBarSnapshot(snapshot).catch((error) => {
      console.error('Failed to update the desktop menu bar snapshot:', error)
    })
  }, [desktopApi, snapshot])

  useEffect(
    () => () => {
      void desktopApi?.updateMenuBarSnapshot(EMPTY_MENU_BAR_SNAPSHOT).catch(() => {
        // The renderer may already be closing.
      })
    },
    [desktopApi]
  )

  return null
}

export function DesktopMenuBarBridge() {
  if (!window.vestryDesktop?.updateMenuBarSnapshot) return null
  return <DesktopMenuBarBridgeActive />
}
