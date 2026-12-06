import * as transactionApi from '@/components/transactions/api'
import {
  getPeriodDates,
  getComparisonSummaryParams,
  rollingMonthDates,
} from '@/components/transactions/periodRange'
import {
  transactionListView,
  normalizedSearchParamValues,
  readFilterOperator,
  readTransactionDateRange,
} from '@/components/transactions/transactionListView'
import { accountIdentitiesQueryOptions } from '@/shared/api/accountIdentities'
import { getListAccountsAccountsGetQueryOptions } from '@/shared/api/generated/endpoints/accounts/accounts'
import { getListLedgersLedgersGetQueryOptions } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type { Period } from '@/components/transactions/PeriodSelector'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import {
  onlineManager,
  type FetchQueryOptions,
  type QueryClient,
  type QueryKey,
  useQueryClient,
} from '@tanstack/react-query'
import {
  type ReactNode,
  createElement,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
} from 'react'
import { useLocation } from 'react-router'
import { NavigationReadiness } from './WorkspacePageBoundary'
import { useReadNavigationState } from './NavigationState'
import { prefetchNavigationQuery, releaseNavigationQueries } from './navigationQuery'

type ReadState = <T>(key: string, fallback: T) => T

export async function prefetchNavigationData(
  client: QueryClient,
  href: string,
  timezone: string,
  userId: string,
  read: ReadState = (_key, fallback) => fallback,
  isCurrent: () => boolean = () => true,
  firstScreenOnly = false
) {
  const url = new URL(href, 'https://vestry.local')
  const pathname = url.pathname
  const warm = <T, K extends QueryKey>(
    options: FetchQueryOptions<T, Error, T, K>,
    primary = true
  ) => {
    if (!isCurrent()) return Promise.resolve()
    if (firstScreenOnly) {
      const state = client.getQueryState(options.queryKey)
      if (
        !primary ||
        state?.data !== undefined ||
        state?.status === 'error' ||
        !onlineManager.isOnline()
      ) {
        return Promise.resolve()
      }
    }
    return prefetchNavigationQuery(client, options)
  }
  const reads: Promise<unknown>[] = []
  const financial = ['/overview', '/accounts', '/transactions', '/settings/general'].includes(
    pathname
  )
  if (financial) {
    reads.push(warm(getListLedgersLedgersGetQueryOptions(), pathname !== '/transactions'))
    if (pathname === '/overview' || pathname === '/settings/general') {
      reads.push(warm(accountIdentitiesQueryOptions(), false))
    } else {
      reads.push(warm(getListAccountsAccountsGetQueryOptions(), pathname === '/accounts'))
    }
  }
  if (['/overview', '/accounts', '/transactions'].includes(pathname)) {
    if (pathname === '/overview') {
      const period = read<Period>('overview:period', 'mtd')
      const range =
        period === 'custom'
          ? { start: read('overview:customStartDate', ''), end: read('overview:customEndDate', '') }
          : getPeriodDates(period, timezone)
      if (range?.start && range.end) {
        reads.push(warm(transactionApi.overviewPeriodQueryOptions(range.start, range.end)))
      }
    } else if (pathname === '/accounts') {
      const range = rollingMonthDates(timezone)
      reads.push(warm(transactionApi.overviewPeriodQueryOptions(range.start, range.end), false))
      reads.push(warm(transactionApi.categoryMatrixQueryOptions({ months: 12 }), false))
    } else {
      const linkedRange = readTransactionDateRange(url.searchParams)
      const view = transactionListView({
        period: linkedRange ? 'custom' : read<Period>('transactions:period', 'mtd'),
        timezone,
        customStartDate: linkedRange?.start ?? read('transactions:customStartDate', ''),
        customEndDate: linkedRange?.end ?? read('transactions:customEndDate', ''),
        accountId: url.searchParams.get('account_id')?.trim() || null,
        tags: normalizedSearchParamValues(url.searchParams, 'tag'),
        categoryIds: normalizedSearchParamValues(url.searchParams, 'category'),
        tagOperator: readFilterOperator(url.searchParams, 'tag_operator'),
        categoryOperator: readFilterOperator(url.searchParams, 'category_operator'),
      })
      const page =
        read('transactions:filterKey', view.filterKey) === view.filterKey
          ? read('transactions:page', 1)
          : 1
      reads.push(
        warm(
          transactionApi.transactionsListQueryOptions({
            ...view.summaryParams,
            page,
            limit: view.limit,
          })
        )
      )
      reads.push(warm(transactionApi.transactionSummaryQueryOptions(view.summaryParams), false))
      const comparison = getComparisonSummaryParams(view.startDate, view.endDate)
      if (comparison)
        reads.push(
          warm(
            transactionApi.transactionSummaryQueryOptions({ ...view.summaryParams, ...comparison }),
            false
          )
        )
    }
  } else if (pathname === '/settings/plan-usage') {
    const { planUsageQueryOptions } = await import('@/components/settings/usePlanUsage')
    const { getLocalDateKey } = await import('@/hooks/useLocalDateKey')
    const today = getLocalDateKey(new Date(), timezone)
    reads.push(warm(planUsageQueryOptions(userId, today.slice(0, 7), today, timezone)))
  } else if (pathname === '/settings/ai-usage') {
    const { aiUsageQueryOptions } = await import('@/components/settings/aiUsageQuery')
    const linkedStart = url.searchParams.get('start_date')
    const linkedEnd = url.searchParams.get('end_date')
    const range =
      linkedStart && linkedEnd
        ? { start: linkedStart, end: linkedEnd }
        : getPeriodDates('30d', timezone)
    if (range)
      reads.push(warm(aiUsageQueryOptions(userId, timezone, range.start, range.end, 1, 100)))
  } else if (pathname === '/settings/skills') {
    const { skillsCatalogQueryOptions } = await import('@/pages/SkillsPage')
    reads.push(warm(skillsCatalogQueryOptions()))
  } else if (pathname === '/settings/memory/dream') {
    const { dreamProfileQueryOptions } = await import('@/hooks/useDreamProfile')
    reads.push(warm(dreamProfileQueryOptions(userId)))
  } else if (pathname === '/settings/ai-models') {
    const { MODEL_PREFERENCES_QUERY_KEY, fetchModelPreferences } = await import(
      '@/components/settings/modelPreferences'
    )
    reads.push(
      warm({
        queryKey: MODEL_PREFERENCES_QUERY_KEY,
        queryFn: fetchModelPreferences,
        staleTime: 30_000,
      })
    )
  } else if (pathname === '/settings/archived-chats') {
    const { archivedSessionListQueryOptions } = await import(
      '@/features/chat/archivedSessionListQuery'
    )
    reads.push(warm(archivedSessionListQueryOptions(userId)))
  } else if (pathname === '/settings/memory' || pathname === '/memory') {
    const { memoryWikiQueryOptions } = await import('@/hooks/useMemoryFiles')
    reads.push(warm(memoryWikiQueryOptions(userId)))
  } else if (pathname === '/settings/suggested-prompts') {
    const { suggestionSettingsQueryOptions } = await import(
      '@/components/settings/suggestionSettings'
    )
    reads.push(warm(suggestionSettingsQueryOptions(userId)))
  } else if (pathname === '/settings/profile') {
    const { bookkeepingActivityQueryOptions } = await import(
      '@/components/settings/bookkeepingActivityQuery'
    )
    reads.push(warm(bookkeepingActivityQueryOptions(timezone), false))
  }
  await Promise.all(reads)
}

export function usePrefetchNavigationData() {
  const client = useQueryClient()
  const { me } = useUserAuth()
  const userId = me?.id
  const timezone = me?.timezone
  const read = useReadNavigationState()
  const alive = useRef(true)
  useLayoutEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  return useCallback(
    (href: string, firstScreenOnly = false) => {
      if (!userId || !timezone) return
      return prefetchNavigationData(
        client,
        href,
        timezone,
        userId,
        read,
        () =>
          alive.current &&
          (!firstScreenOnly || window.location.pathname + window.location.search === href),
        firstScreenOnly
      ).catch(() => {})
    },
    [client, read, timezone, userId]
  )
}

/** Covers keyboard shortcuts, browser history, and direct entry as well as links. */
export function NavigationDataWarmup({ children }: { children?: ReactNode }) {
  const client = useQueryClient()
  const location = useLocation()
  const warm = usePrefetchNavigationData()
  useEffect(() => {
    warm(`${location.pathname}${location.search}`)
  }, [location.pathname, location.search, warm])
  useEffect(() => () => releaseNavigationQueries(client), [client])
  useEffect(() => {
    const refresh = () => {
      void client.invalidateQueries({
        predicate: (query) =>
          query.queryKey[0] === 'chat-session-list' &&
          (query.queryKey[3] as { archived?: boolean } | undefined)?.archived === true,
      })
    }
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refresh)
    return () => window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refresh)
  }, [client])
  return createElement(NavigationReadiness.Provider, { value: warm }, children)
}
