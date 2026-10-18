import { VestryIcon } from '@/components/icons/VestryIcon'
import type { ComponentProps } from 'react'
import { budgetNotificationSummary } from './budgetNotificationSummary'
import { installmentNotificationSummary } from './installmentNotificationSummary'
import { ReadyNotificationPanel } from './ReadyNotificationPanel'
import { AutomationNotificationDetails } from './AutomationNotificationDetails'
import { AppSidebarResizeHandle } from '@/components/layout/AppSidebarResizeHandle'
import { MoneyParts } from '@/components/common/MoneyParts'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { SubscriptionNotificationDetails } from './SubscriptionNotificationDetails'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { useSubscriptions } from '@/components/subscriptions/api'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { toggleFilterSelection } from '@/lib/filterSelection'
import { TransactionFilterChip } from '@/components/transactions/TransactionFilterChips'
import { VestryCard } from '@/components/ui/VestryCard'
import { NotificationMenu } from './NotificationMenu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { Star, Clock } from '@/components/icons/AppIcons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
  VestrySelectionMenuSeparator,
} from '@/components/ui/vestry-selection-menu'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { cn } from '@/lib/utils'
import type { Notification, SubscriptionResponse } from '@/shared/api/generated/model'
import {
  Add01Icon,
  StarIcon,
  Clock01Icon,
  InboxIcon,
  AlertCircleIcon,
  CancelCircleIcon,
  BookOpen02Icon,
  Calendar03Icon,
  CreditCardChangeIcon,
  DashboardSpeed01Icon,
  FilterHorizontalIcon,
  Notification03Icon,
  WorkflowCircle06Icon,
  AiBrain01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { formatDistanceToNowStrict } from 'date-fns'
import { lazy, Suspense, memo, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { useSearchParams } from 'react-router'
import { type NotificationCategory, useNotificationRead, useNotifications } from './hooks'
import { NotificationGroupHeader, NotificationUnreadDot } from './NotificationMicrointeractions'
import { useNotificationGroups } from './useNotificationGroups'
import './notification-microinteractions.css'

const BudgetNotificationDetails = lazy(() => import('./BudgetNotificationDetails'))
const UsageNotificationDetails = lazy(() => import('./UsageNotificationDetails'))
const InstallmentNotificationDetails = lazy(() => import('./InstallmentNotificationDetails'))

const NotificationMemoryDiff = lazy(() =>
  import('./NotificationMemoryDiff').then((module) => ({ default: module.NotificationMemoryDiff }))
)

// Notification-list-only duotone variant: raised page solid, facing page light grey.
// Keep the original book geometry and outline; do not fill the open outer edge.
function NotificationCategoryIcon(props: ComponentProps<typeof HugeiconsIcon>) {
  return props.icon === AiBrain01Icon
    ? <VestryIcon name="ui_brain" size={props.size ?? 20} classicIcon={AiBrain01Icon} className={props.className} />
    : <HugeiconsIcon {...props} />
}

const notificationBookIcon: IconSvgElement = BookOpen02Icon.map(
  ([tag, attributes], index): IconSvgElement[number] => [tag, {
    ...attributes,
    ...(index < 2 ? { fill: 'currentColor', fillOpacity: index === 0 ? 1 : 0.22 } : {}),
  }]
)

const categories = [
  { value: 'all', label: 'All types', icon: Notification03Icon },
  { value: 'memory', label: 'Memory', icon: BookOpen02Icon },
  { value: 'subscription', label: 'Subscriptions', icon: Calendar03Icon },
  { value: 'installment', label: 'Installments', icon: CreditCardChangeIcon },
  { value: 'budget', label: 'Budget', icon: DashboardSpeed01Icon },
  { value: 'usage', label: 'AI usage', icon: AiBrain01Icon },
  { value: 'automation', label: 'Automations', icon: WorkflowCircle06Icon },
] as const

const NotificationRow = memo(function NotificationRow({
  item,
  subscription,
  selected,
  onSelect,
  onRemoved,
  onRead,
  hidden = false,
}: {
  item: Notification
  subscription?: SubscriptionResponse
  selected: boolean
  onSelect: (item: Notification) => void
  onRemoved: (id: number) => void
  onRead: (id: number, read: boolean) => void
  hidden?: boolean
}) {
  const unread = !item.read_at
  const muted = !unread && !selected
  const readTextClass = cn('notification-read-text', muted && 'opacity-80 dark:opacity-70')
  const category = categories.find((entry) => entry.value === item.category) ?? categories[0]
  const installment = item.category === 'installment' ? installmentNotificationSummary(item) : null
  const renewal =
    item.category === 'subscription' &&
    item.payment_date &&
    item.payment_amount != null &&
    item.payment_currency
  const defaultAvatar = (
    <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-muted/70 text-muted-foreground">
      <NotificationCategoryIcon icon={item.category === 'memory' ? notificationBookIcon : category.icon} size={20} strokeWidth={1.6} aria-hidden />
    </span>
  )
  return (
    <li hidden={hidden}>
      <NotificationMenu item={item} onRemoved={onRemoved} onRead={onRead}>
        <button
          type="button"
          data-notification-id={item.id}
          data-read={!unread}
          aria-current={selected ? 'true' : undefined}
          onClick={() => onSelect(item)}
          className={cn(
            'group flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
            !unread && 'notification-read-transition',
            selected ? 'bg-muted/80' : 'hover:bg-muted/50'
          )}
        >
          {subscription ? (
            <span className="flex size-10 shrink-0 items-center justify-center">
              <SubscriptionBrandMark
                name={subscription.name}
                sourceUrl={subscription.source_url}
                iconSource={subscription.icon_source}
                iconUrl={subscription.icon_url}
                size="md"
                fallback={defaultAvatar}
              />
            </span>
          ) : (
            defaultAvatar
          )}
          <span className="min-w-0 flex-1">
            <span className="flex items-center">
              <NotificationUnreadDot unread={unread} />
              <span
                className={cn(
                  'truncate text-[13px] font-medium',
                  readTextClass,
                  muted ? 'text-muted-foreground' : 'text-black dark:text-white'
                )}
              >
                {installment?.title ?? (item.category === 'budget' ? item.title.replace(/ budget$/i, '') : item.title)}
              </span>
            </span>
            <span className={cn('mt-1 block truncate text-xs text-muted-foreground', readTextClass)}>
              {installment ? (
                <>
                  {installment.subtitle}
                  {installment.payment && (
                    <>
                      {' · '}
                      <MoneyParts
                        amount={installment.payment.amount}
                        currency={installment.payment.currency}
                        options={currencyMoneyOptions(installment.payment.currency)}
                        className="text-xs"
                      />
                    </>
                  )}
                </>
              ) : renewal
                ? `Renewed ${dateFromLocalDateKey(item.payment_date!).toLocaleDateString(undefined, { month: 'long', day: 'numeric' })}`
                : item.category === 'budget'
                  ? budgetNotificationSummary(item.body)
                  : item.body}
            </span>
          </span>
          <span className="flex shrink-0 flex-col items-end gap-1 text-[11px] text-subtle">
            {item.favorite && <Star size={12} aria-label="Favorite" />}
            {item.snoozed_until && new Date(item.snoozed_until) > new Date() && (
              <Clock size={12} aria-label="Snoozed" />
            )}
            {item.severity !== 'info' && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span aria-label={item.severity === 'error' ? 'Failed' : 'Warning'}>
                    <HugeiconsIcon
                      icon={item.severity === 'error' ? CancelCircleIcon : AlertCircleIcon}
                      size={14}
                      strokeWidth={1.6}
                      className={
                        item.severity === 'error' ? 'text-destructive' : 'text-muted-foreground'
                      }
                    />
                  </span>
                </TooltipTrigger>
                <TooltipContent>{item.severity === 'error' ? 'Failed' : 'Warning'}</TooltipContent>
              </Tooltip>
            )}
            {renewal ? (
              <span className={cn('text-xs text-muted-foreground', readTextClass)}>
                <MoneyParts
                  amount={item.payment_amount!}
                  currency={item.payment_currency!}
                  options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  className="text-xs"
                />
              </span>
            ) : (
              <time className={readTextClass} dateTime={item.occurred_at} title={new Date(item.occurred_at).toLocaleString()}>
                {formatDistanceToNowStrict(new Date(item.occurred_at))}
              </time>
            )}
          </span>
        </button>
      </NotificationMenu>
    </li>
  )
})

export default function NotificationsPage() {
  const { me } = useUserAuth()
  return <NotificationInbox key={me?.id ?? 'signed-out'} />
}

function NotificationInbox() {
  const timezone = useProfileTimezone()
  const panesRef = useRef<HTMLDivElement>(null)
  const listPaneRef = useRef<HTMLDivElement>(null)
  const [listWidth, setListWidth] = useState<number | null>(null)
  const [maximumListWidth, setMaximumListWidth] = useState(640)
  useEffect(() => {
    const panes = panesRef.current
    if (!panes || typeof ResizeObserver === 'undefined') return
    const updateBounds = () => {
      if (panes.clientWidth > 0) {
        setMaximumListWidth(Math.max(280, Math.min(640, panes.clientWidth - 320)))
      }
    }
    updateBounds()
    const observer = new ResizeObserver(updateBounds)
    observer.observe(panes)
    return () => observer.disconnect()
  }, [])
  const resizeList = useCallback((width: number) => {
    setListWidth(Math.max(280, Math.min(maximumListWidth, width)))
  }, [maximumListWidth])
  const [params, setParams] = useSearchParams()
  const selectedCategories = categories
    .filter((entry) => entry.value !== 'all' && params.getAll('category').includes(entry.value))
    .map((entry) => entry.value as NotificationCategory)
  const buttonHover = 'hover:bg-surface-soft dark:hover:bg-control-hover'
  const unread = params.get('unread') === 'true'
  const favorite = params.get('favorite') === 'true'
  const showSnoozed = params.get('snoozed') === 'true'
  const [filterOpen, setFilterOpen] = useState(false)
  const [selectedSnapshot, setSelectedSnapshot] = useState<Notification | null>(null)
  const [selectionView, setSelectionView] = useState<string | null>(null)
  const [collapsedGroups, setCollapsedGroups] = useState({ Unread: false, Read: false })
  const query = useNotifications(selectedCategories, unread, favorite, showSnoozed)
  const markRead = useNotificationRead()
  const loadedItems = useMemo(() => query.data?.pages.flatMap((page) => page.items) ?? [], [query.data])
  const viewScope = JSON.stringify([selectedCategories, unread, favorite, showSnoozed])
  const loadedSelection = loadedItems.find((item) => item.id === selectedSnapshot?.id)
  // Read mutations update the cache before the filtered refetch. Keep that real
  // state in the selection snapshot so its dot can finish exiting in-place.
  if (loadedSelection && loadedSelection !== selectedSnapshot) setSelectedSnapshot(loadedSelection)
  const items = useMemo(() => {
    if (!unread || selectionView !== viewScope || !selectedSnapshot?.read_at ||
        loadedItems.some((item) => item.id === selectedSnapshot.id) || query.isPlaceholderData) {
      return loadedItems
    }
    const retained = [...loadedItems]
    // Match the API's occurred_at DESC, id DESC order, including new arrivals.
    const selectedTime = Date.parse(selectedSnapshot.occurred_at)
    const index = retained.findIndex((item) => {
      const time = Date.parse(item.occurred_at)
      return time < selectedTime || (time === selectedTime && item.id < selectedSnapshot.id)
    })
    retained.splice(index < 0 ? retained.length : index, 0, selectedSnapshot)
    return retained
  }, [loadedItems, query.isPlaceholderData, selectedSnapshot, selectionView, unread, viewScope])
  const groups = useNotificationGroups(items, viewScope, query.isPlaceholderData)
  const subscriptions = useSubscriptions(
    false,
    getLocalDateKey(new Date(), timezone),
    items.some((item) => item.category === 'subscription' && Boolean(item.source_id))
  )
  const subscriptionById = useMemo(
    () =>
      new Map(
        (subscriptions.data?.items ?? []).map((subscription) => [subscription.id, subscription])
      ),
    [subscriptions.data]
  )
  const selected = items.find((item) => item.id === selectedSnapshot?.id) ?? selectedSnapshot
  const onRemoved = useCallback(
    (id: number) => setSelectedSnapshot((current) => (current?.id === id ? null : current)),
    []
  )
  const onRead = useCallback(
    (id: number, read: boolean) =>
      setSelectedSnapshot((current) =>
        current?.id === id
          ? { ...current, read_at: read ? new Date().toISOString() : null }
          : current
      ),
    []
  )
  const selectNotification = useCallback(
    (item: Notification) => {
      setSelectedSnapshot(item)
      setSelectionView(viewScope)
      if (!item.read_at)
        markRead.mutate(
          { ids: [item.id], read: true },
          {
            onSuccess: () =>
              setSelectedSnapshot((current) =>
                current?.id === item.id
                  ? { ...current, read_at: new Date().toISOString() }
                  : current
              ),
          }
        )
    },
    [markRead.mutate, viewScope]
  )
  function updateCategories(values: NotificationCategory[]) {
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous)
        next.delete('category')
        for (const value of values) next.append('category', value)
        return next
      },
      { replace: true }
    )
  }
  function updateFilter(key: string, value: string | null) {
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous)
        if (value) next.set(key, value)
        else next.delete(key)
        return next
      },
      { replace: true }
    )
    setFilterOpen(false)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      {(markRead.isError || query.isError) && (
        <div
          role="alert"
          className="flex items-center justify-between px-6 py-2 text-xs text-destructive"
        >
          <span>
            {markRead.isError
              ? 'Could not update read status.'
              : 'Could not refresh notifications.'}
          </span>
          <Button
            variant="ghost"
            size="sm"
            className={buttonHover}
            onClick={() =>
              markRead.isError && markRead.variables
                ? markRead.mutate(markRead.variables)
                : query.refetch()
            }
          >
            Retry
          </Button>
        </div>
      )}
      <div ref={panesRef} className="flex min-h-0 flex-1">
        <div
          ref={listPaneRef}
          style={{
            '--notification-list-width': listWidth === null ? undefined : `${Math.min(listWidth, maximumListWidth)}px`,
          } as CSSProperties}
          className={cn(
            'relative flex min-h-0 w-full shrink-0 flex-col md:w-[var(--notification-list-width,390px)] lg:w-[var(--notification-list-width,430px)] md:min-w-[280px] md:max-w-[max(280px,calc(100%_-_320px))] md:border-r md:border-border-soft',
            selected && 'hidden md:flex'
          )}
        >
          <AccountsWorkspaceHeader
            className="[&_nav>div>span]:text-black dark:[&_nav>div>span]:text-white"
            breadcrumbs={[{ label: 'Notifications', icon: Notification03Icon }]}
            actions={
              <div className="flex items-center gap-1">
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label="Unread only"
                      aria-pressed={unread}
                      className={cn(
                        buttonHover,
                        'rounded-full',
                        unread && 'bg-muted dark:bg-control-hover'
                      )}
                      onClick={() => updateFilter('unread', unread ? null : 'true')}
                    >
                      <HugeiconsIcon icon={InboxIcon} size={16} strokeWidth={1.6} />
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent>Unread only</TooltipContent>
                </Tooltip>
                <Popover open={filterOpen} onOpenChange={setFilterOpen}>
                  <PopoverTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label="Filter notifications"
                      className={cn(
                        buttonHover,
                        (selectedCategories.length > 0 || favorite || showSnoozed) && 'bg-muted'
                      )}
                    >
                      <HugeiconsIcon icon={FilterHorizontalIcon} size={15} strokeWidth={1.6} />
                    </Button>
                  </PopoverTrigger>
                  <VestrySelectionMenuContent align="end" className="w-52">
                    <VestrySelectionMenuLabel>Type</VestrySelectionMenuLabel>
                    {categories.map((entry) => (
                      <VestrySelectionMenuOption
                        key={entry.value}
                        label={entry.label}
                        icon={<NotificationCategoryIcon icon={entry.icon} size={16} strokeWidth={1.6} aria-hidden />}
                        selected={
                          entry.value === 'all'
                            ? selectedCategories.length === 0
                            : selectedCategories.includes(entry.value)
                        }
                        onSelect={() =>
                          updateCategories(
                            entry.value === 'all'
                              ? []
                              : toggleFilterSelection(selectedCategories, entry.value)
                          )
                        }
                      />
                    ))}
                    <VestrySelectionMenuSeparator />
                    <VestrySelectionMenuOption
                      label="Favorites"
                      icon={<HugeiconsIcon icon={StarIcon} size={16} strokeWidth={1.6} aria-hidden />}
                      selected={favorite}
                      onSelect={() => updateFilter('favorite', favorite ? null : 'true')}
                    />
                    <VestrySelectionMenuOption
                      label="Show snoozed"
                      icon={<HugeiconsIcon icon={Clock01Icon} size={16} strokeWidth={1.6} aria-hidden />}
                      selected={showSnoozed}
                      onSelect={() => updateFilter('snoozed', showSnoozed ? null : 'true')}
                    />
                  </VestrySelectionMenuContent>
                </Popover>
              </div>
            }
          />
          {(selectedCategories.length > 0 || favorite || showSnoozed) && (
            <VestryCard
              className="mx-2 mb-2 flex shrink-0 flex-wrap items-center gap-1.5 p-2"
              aria-label="Active notification filters"
            >
              {[
                ...(selectedCategories.length > 0
                  ? [
                      {
                        key: 'category',
                        label: 'Type',
                        value: '',
                        values: categories
                          .filter((entry) =>
                            selectedCategories.includes(entry.value as NotificationCategory)
                          )
                          .map((entry) => entry.label),
                        icon: <HugeiconsIcon icon={Notification03Icon} size={12} aria-hidden />,
                      },
                    ]
                  : []),
                ...(favorite
                  ? [
                      {
                        key: 'favorite',
                        label: 'Favorite',
                        value: 'Yes',
                        icon: <Star size={12} aria-hidden />,
                      },
                    ]
                  : []),
                ...(showSnoozed
                  ? [
                      {
                        key: 'snoozed',
                        label: 'Snoozed',
                        value: 'Included',
                        icon: <Clock size={12} aria-hidden />,
                      },
                    ]
                  : []),
              ].map((filter) => (
                <TransactionFilterChip
                  key={filter.key}
                  fieldLabel={filter.label}
                  fieldIcon={filter.icon}
                  values={filter.values ?? [filter.value]}
                  pluralLabel={filter.key === 'category' ? 'types' : 'values'}
                  operator="any"
                  onValueClick={() => setFilterOpen(true)}
                  onClear={() => updateFilter(filter.key, null)}
                  clearLabel={`Remove ${filter.label} filter`}
                />
              ))}
              <Button
                variant="ghost"
                size="icon-sm"
                className={cn(buttonHover, 'size-6')}
                aria-label="Add notification filter"
                onClick={() => setFilterOpen(true)}
              >
                <HugeiconsIcon icon={Add01Icon} size={14} strokeWidth={1.6} aria-hidden />
              </Button>
            </VestryCard>
          )}
          <section
            aria-label="Notification list"
            aria-busy={query.isFetching}
            className="flex min-h-0 flex-1 flex-col overflow-y-auto px-2 pb-2"
          >
            {query.isPending && !query.data && (
              <output
                aria-label="Loading notifications"
                className="flex flex-1 items-center justify-center"
              />
            )}
            {!query.isPending && !query.isError && items.length === 0 && (
              <div className="flex flex-1 flex-col items-center justify-center gap-3 px-3 text-center">
                <p className="text-sm text-muted-foreground">
                  {unread ? 'No unreads' : 'No notifications'}
                </p>
                {unread && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className={cn(buttonHover, 'text-black dark:text-white')}
                    onClick={() => setParams({}, { replace: true })}
                  >
                    Show all notifications
                  </Button>
                )}
              </div>
            )}
            <ul className="flex flex-col gap-px">
              {groups.flatMap(({ label, items: groupItems }) => [
                label && (
                  <li key={`group-${label}`} className="py-1">
                    <NotificationGroupHeader
                      label={label}
                      count={groupItems.length}
                      collapsed={collapsedGroups[label]}
                      onToggle={() =>
                        setCollapsedGroups((current) => ({ ...current, [label]: !current[label] }))
                      }
                    />
                  </li>
                ),
                ...groupItems.map((item) => (
                  <NotificationRow
                    key={item.id}
                    item={item}
                    hidden={label ? collapsedGroups[label] : false}
                    subscription={
                      item.category === 'subscription' && item.source_id
                        ? subscriptionById.get(item.source_id)
                        : undefined
                    }
                    selected={item.id === selected?.id}
                    onSelect={selectNotification}
                    onRemoved={onRemoved}
                    onRead={onRead}
                  />
                )),
              ])}
            </ul>
            {query.hasNextPage && (
              <Button
                variant="ghost"
                size="sm"
                className={cn(buttonHover, 'mt-3 w-full')}
                disabled={query.isFetchingNextPage || query.isPlaceholderData}
                onClick={() => query.fetchNextPage()}
              >
                Load more
              </Button>
            )}
          </section>
          <AppSidebarResizeHandle
            ariaLabel="Resize notification list"
            minimumSize={280}
            maximumSize={maximumListWidth}
            defaultSize={typeof window !== 'undefined' && window.innerWidth >= 1024 ? 430 : 390}
            getCurrentSize={() => listPaneRef.current?.getBoundingClientRect().width || listWidth || 390}
            setSize={resizeList}
          />
        </div>
        <section
          aria-label="Notification details"
          className={cn(
            'relative min-w-0 flex-1 overflow-hidden',
            !selected && 'hidden md:flex md:items-center md:justify-center'
          )}
        >
          {selected ? (
            <ReadyNotificationPanel item={selected}>
              {(selected) => {
                const selectedCategory = categories.find((entry) => entry.value === selected.category) ?? categories[0]
                const selectedSubscription = selected.source_id ? subscriptionById.get(selected.source_id) : undefined
                return <>

              {selected.category === 'subscription' && selected.source_id && subscriptions.isPending && (
                <span hidden data-notification-detail-loading />
              )}
              <AccountsWorkspaceHeader
                className="notification-detail-header sticky top-0 -mb-[45px] border-b border-border-soft [&_nav>div>span]:text-black dark:[&_nav>div>span]:text-white"
                breadcrumbs={[
                  {
                    label:
                      selected.category === 'subscription' || selected.category === 'memory'
                        ? selected.title
                        : selectedCategory.label,
                    icon: selectedCategory.icon,
                    iconNode: selectedSubscription ? (
                      <SubscriptionBrandMark
                        name={selectedSubscription.name}
                        sourceUrl={selectedSubscription.source_url}
                        iconSource={selectedSubscription.icon_source}
                        iconUrl={selectedSubscription.icon_url}
                        size="sm"
                        className="size-4"
                        fallback={
                          <NotificationCategoryIcon
                            icon={selectedCategory.icon}
                            size={15}
                            strokeWidth={1.6}
                            aria-hidden
                          />
                        }
                      />
                    ) : undefined,
                  },
                ]}
                actions={
                  <Button
                    variant="ghost"
                    size="sm"
                    className={cn(buttonHover, 'md:hidden')}
                    onClick={() => setSelectedSnapshot(null)}
                  >
                    Back
                  </Button>
                }
              />
              <div className={cn('mx-auto px-6 py-8 lg:px-12 lg:py-12', selected.category === 'budget' || selected.category === 'memory' ? 'max-w-7xl' : selected.category === 'usage' || selected.category === 'installment' ? 'max-w-5xl' : 'max-w-3xl')}>
                <div className="mb-10 h-8 md:h-4" aria-hidden />
                {selected.category === 'subscription' ? (
                  <SubscriptionNotificationDetails
                    item={selected}
                    subscription={
                      selected.source_id ? subscriptionById.get(selected.source_id) : undefined
                    }
                  />
                ) : selected.category === 'installment' ? (
                  <Suspense fallback={<span hidden data-notification-detail-loading />}>
                    <InstallmentNotificationDetails item={selected} />
                  </Suspense>
                ) : selected.category === 'budget' ? (
                  <Suspense fallback={<span hidden data-notification-detail-loading />}>
                    <BudgetNotificationDetails item={selected} />
                  </Suspense>
                ) : selected.category === 'usage' ? (
                  <Suspense fallback={<span hidden data-notification-detail-loading />}>
                    <UsageNotificationDetails item={selected} />
                  </Suspense>
                ) : selected.category === 'automation' ? (
                  <AutomationNotificationDetails item={selected} />
                ) : selected.category === 'memory' ? (
                  <Suspense fallback={<span hidden data-notification-detail-loading />}>
                    <NotificationMemoryDiff
                      notificationId={selected.id}
                      revisionKey={selected.event_key}
                      title={selected.title}
                      occurredAt={selected.occurred_at}
                      topicId={new URLSearchParams(selected.href.split('?')[1]).get('topic') ?? undefined}
                    />
                  </Suspense>
                ) : (
                  <>
                    <h1 className="vestry-type-title text-foreground">
                      {selected.title}
                    </h1>
                    <time
                      dateTime={selected.occurred_at}
                      className="vestry-type-small mt-3 block text-muted-foreground"
                    >
                      {new Date(selected.occurred_at).toLocaleString(undefined, {
                        timeZone: timezone,
                        dateStyle: 'medium',
                        timeStyle: 'short',
                      })}
                    </time>
                    <p className="mt-8 whitespace-pre-wrap break-words text-sm leading-7 text-secondary-text">
                      {selected.body}
                    </p>
                  </>
                )}
              </div>
                </>
              }}
            </ReadyNotificationPanel>
          ) : (
            <div className="flex flex-col items-center gap-4 text-muted-foreground">
              <HugeiconsIcon
                icon={InboxIcon}
                size={48}
                strokeWidth={1}
                className="opacity-60"
                aria-hidden
              />
              <p className="text-xs">No notification selected</p>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
