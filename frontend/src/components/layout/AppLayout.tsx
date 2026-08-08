import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { PerformanceMonitor } from '@/components/dev/PerformanceMonitor'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
  VestrySelectionMenuSeparator,
} from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useUnreadAutomationRunCount } from '@/features/automations/hooks'
import { useDreamProfileStatus } from '@/hooks/useCuratedMemory'
import { formatLongLocalDateKey, useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { requestBetaFeedback } from '@/lib/betaFeedback'
import { cn } from '@/lib/utils'
import {
  CHAT_SESSION_TAG_FILTERS,
  type ChatSessionDateFilter,
  type ChatSessionGroupMode,
  ChatSessionSidebar,
} from '@/pages/ChatPage/ChatSessionSidebar'
import { WeatherIcon } from '@/pages/ChatPage/ContextBar'
import { useEnvironmentContext } from '@/pages/ChatPage/useEnvironmentContext'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import { isLocalAppMode } from '@/shared/api/runtime'
import {
  BookOpen02Icon,
  BubbleChatIcon,
  Calendar03Icon,
  CreditCardChangeIcon,
  DashboardSpeed01Icon,
  HelpCircleIcon,
  Home03Icon,
  Layers01Icon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  LogoutSquare01Icon,
  Menu01Icon,
  MoreHorizontalIcon,
  PencilEdit02Icon,
  Settings02Icon,
  Target02Icon,
  TransactionIcon,
  WalletCardsIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import NumberFlow from '@number-flow/react'
import type {
  CSSProperties,
  KeyboardEvent,
  MouseEvent,
  MutableRefObject,
  PointerEvent,
} from 'react'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router'
import '@/components/ui/GlobalNav.css'
import { AppGlobalSearch } from '@/components/layout/AppGlobalSearch'
import { AppLayoutSpendToolbar } from '@/components/layout/AppLayoutSpendToolbar'
import { DesktopNavigationControls } from '@/components/layout/DesktopNavigationControls'
import type {
  AppLayoutChatOutletContext,
  ChatSessionPanelApi,
} from '@/components/layout/appLayoutChatOutletContext'
import { setAppSidebarResizing } from '@/components/layout/appSidebarResizeLifecycle'
import {
  type ElectronTitlebarGeometry,
  type ElectronTitlebarRect,
  resolveElectronTitlebarGeometry,
} from '@/components/layout/electronTitlebarGeometry'

type SidebarIcon = any

/**
 * Keep the active route outside AppLayout's resize render cycle. The outlet
 * context is memoized, so shell-only state changes (including resize start and
 * stop) should not make a long chat transcript render again.
 */
const StableLayoutOutlet = memo(function StableLayoutOutlet({
  context,
}: {
  context: AppLayoutChatOutletContext
}) {
  return <Outlet context={context} />
})

const StableChatSessionSidebar = memo(ChatSessionSidebar)

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
  /** Active only for exact `/chat` (not `/chat/reports`, etc.) */
  activeChatRoot?: boolean
  iconBadge?: boolean
  badgeCount?: number
  /** Semantic pick for finance / quant workflows (Hugeicons icon object). */
  icon: SidebarIcon
}

type SidebarSection = {
  /** Omit for a label-free block (e.g. Ask Vestry links before Core Ledger) */
  title?: string
  items: MenuItem[]
}

const CHAT_HISTORY_DATE_FILTERS: Array<{ value: ChatSessionDateFilter; label: string }> = [
  { value: 'all', label: 'All' },
  { value: 'today', label: 'Today' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
]

const SIDEBAR_WIDTH_STORAGE_KEY = 'vestry:app-sidebar-width'
const SIDEBAR_DEFAULT_WIDTH = 248
const SIDEBAR_MIN_WIDTH = 220
const SIDEBAR_MAX_WIDTH = 360
const SIDEBAR_TOGGLE_MS = 300
/** Delay before dismissing the collapsed-desktop peek so the cursor can reach the panel. */
const SIDEBAR_PEEK_CLOSE_MS = 160
/** Left-edge hit target width while the desktop sidebar is collapsed. */
const SIDEBAR_PEEK_EDGE_PX = 12
/** Matches Tailwind `pl-2` — desktop shell gutter when the sidebar is fully hidden. */
const DESKTOP_SHELL_GUTTER_PX = 8
type WindowControlsOverlayLike = {
  readonly visible?: boolean
  getTitlebarAreaRect: () => ElectronTitlebarRect
  addEventListener: (type: 'geometrychange', listener: () => void) => void
  removeEventListener: (type: 'geometrychange', listener: () => void) => void
}

function getWindowControlsOverlay(): WindowControlsOverlayLike | null {
  if (typeof window === 'undefined') return null
  const overlay = (
    window.navigator as Navigator & {
      windowControlsOverlay?: WindowControlsOverlayLike
    }
  ).windowControlsOverlay
  return overlay && typeof overlay.getTitlebarAreaRect === 'function' ? overlay : null
}

function clampSidebarWidth(width: number) {
  return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(width)))
}

function readElectronTitlebarGeometry(): ElectronTitlebarGeometry {
  if (typeof window === 'undefined') {
    return resolveElectronTitlebarGeometry({ rect: null })
  }
  const overlay = getWindowControlsOverlay()
  return resolveElectronTitlebarGeometry({
    rect: overlay?.getTitlebarAreaRect() ?? null,
    overlayVisible: overlay?.visible,
  })
}

function useElectronTitlebarGeometry(enabled: boolean): ElectronTitlebarGeometry {
  const [geometry, setGeometry] = useState(() => readElectronTitlebarGeometry())

  useEffect(() => {
    if (!enabled) return
    const update = () => setGeometry(readElectronTitlebarGeometry())
    update()
    const overlay = getWindowControlsOverlay()
    overlay?.addEventListener('geometrychange', update)
    window.addEventListener('resize', update)
    return () => {
      overlay?.removeEventListener('geometrychange', update)
      window.removeEventListener('resize', update)
    }
  }, [enabled])

  return geometry
}

function readStoredSidebarWidth() {
  try {
    if (typeof window === 'undefined') return SIDEBAR_DEFAULT_WIDTH
    const raw = window.localStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY)
    const parsed = raw ? Number.parseFloat(raw) : Number.NaN
    return Number.isFinite(parsed) ? clampSidebarWidth(parsed) : SIDEBAR_DEFAULT_WIDTH
  } catch {
    return SIDEBAR_DEFAULT_WIDTH
  }
}

function ChatListControlsPopover({
  groupMode,
  dateFilter,
  tagFilter,
  onGroupModeChange,
  onDateFilterChange,
  onTagFilterChange,
}: {
  groupMode: ChatSessionGroupMode
  dateFilter: ChatSessionDateFilter
  tagFilter: string
  onGroupModeChange: (value: ChatSessionGroupMode) => void
  onDateFilterChange: (value: ChatSessionDateFilter) => void
  onTagFilterChange: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const hasActiveFilter = dateFilter !== 'all' || tagFilter !== 'all' || groupMode !== 'date'
  const selectGroupMode = (value: ChatSessionGroupMode) => {
    onGroupModeChange(value)
    setOpen(false)
  }
  const selectDateFilter = (value: ChatSessionDateFilter) => {
    onDateFilterChange(value)
    setOpen(false)
  }
  const selectTagFilter = (value: string) => {
    onTagFilterChange(value)
    setOpen(false)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label="Chat list group and filter"
          className={cn(
            'size-6 shrink-0 bg-transparent text-zinc-500 transition-[color,opacity] hover:bg-transparent hover:text-zinc-900',
            hasActiveFilter
              ? 'text-zinc-900'
              : 'opacity-0 group-hover/chat-list:opacity-100 group-focus-within/chat-list:opacity-100 data-[state=open]:opacity-100'
          )}
        >
          <HugeiconsIcon icon={MoreHorizontalIcon} size={15} strokeWidth={1.7} />
        </Button>
      </PopoverTrigger>
      <VestrySelectionMenuContent align="end" side="bottom" sideOffset={6}>
        <div className="flex flex-col">
          <div className="flex flex-col">
            <VestrySelectionMenuLabel>Group</VestrySelectionMenuLabel>
            {(
              [
                { value: 'date', label: 'Date' },
                { value: 'tag', label: 'Tag' },
                { value: 'none', label: 'None' },
              ] as const
            ).map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={groupMode === option.value}
                onSelect={() => selectGroupMode(option.value)}
              />
            ))}
          </div>

          <VestrySelectionMenuSeparator />

          <div className="flex flex-col">
            <VestrySelectionMenuLabel>Date range</VestrySelectionMenuLabel>
            {CHAT_HISTORY_DATE_FILTERS.map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={dateFilter === option.value}
                onSelect={() => selectDateFilter(option.value)}
              />
            ))}
          </div>

          <VestrySelectionMenuSeparator />

          <div className="flex flex-col">
            <VestrySelectionMenuLabel>Tag</VestrySelectionMenuLabel>
            <VestrySelectionMenuOption
              label="All"
              selected={tagFilter === 'all'}
              onSelect={() => selectTagFilter('all')}
            />
            {CHAT_SESSION_TAG_FILTERS.map((option) => (
              <VestrySelectionMenuOption
                key={option.value}
                label={option.label}
                selected={tagFilter === option.value}
                onSelect={() => selectTagFilter(option.value)}
              />
            ))}
          </div>
        </div>
      </VestrySelectionMenuContent>
    </Popover>
  )
}

interface AppLayoutProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

/** Ask Vestry (no section label); Core Ledger */
function buildSidebarSections({
  unreadAutomationRuns,
}: {
  unreadAutomationRuns: number
}): SidebarSection[] {
  return [
    {
      items: [
        {
          text: 'New',
          href: '/chat?new=1',
          icon: PencilEdit02Icon,
          activeChatRoot: true,
        },
        {
          text: 'Automations',
          href: '/automations',
          icon: WorkflowCircle06Icon,
          badgeCount: unreadAutomationRuns,
        },
      ],
    },
    {
      title: 'Core Ledger',
      items: [
        { text: 'Overview', href: '/quant', icon: Home03Icon },
        { text: 'Transactions', href: '/transactions', icon: TransactionIcon },
        { text: 'Accounts', href: '/accounts', icon: WalletCardsIcon },
        { text: 'Categories', href: '/categories', icon: Layers01Icon },
        { text: 'Budgeting', href: '/budgeting', icon: DashboardSpeed01Icon },
        { text: 'Goals', href: '/goals', icon: Target02Icon },
        { text: 'Subscriptions', href: '/subscriptions', icon: Calendar03Icon },
        { text: 'Installments', href: '/installments', icon: CreditCardChangeIcon },
      ],
    },
  ]
}

function SidebarProfileFooter({
  collapsed,
  onNavigate,
}: {
  collapsed: boolean
  onNavigate: () => void
}) {
  const { me, logout, status } = useUserAuth()
  const navigate = useNavigate()
  const dreamStatus = useDreamProfileStatus(me?.id ?? null, {
    enabled:
      status !== 'loading' && Boolean(me?.authenticated && me.id && me.capabilities?.dreamProfile),
  })
  const [avatarFailed, setAvatarFailed] = useState(false)
  const [accountMenuOpen, setAccountMenuOpen] = useState(false)
  const [helpMenuOpen, setHelpMenuOpen] = useState(false)

  const avatarUrl = me?.avatarUrl?.trim() ?? ''

  useEffect(() => {
    setAvatarFailed(false)
  }, [avatarUrl])

  if (status === 'loading' || !me?.authenticated) return null

  const primary = (me.displayName?.trim() || me.username || 'Account').slice(0, 120)
  const initial = (me.displayName?.trim() || me.username || '?').slice(0, 1).toUpperCase()

  const avatarFrameClass =
    'relative flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-full'

  const avatarBody =
    avatarUrl && !avatarFailed ? (
      <img
        src={avatarUrl}
        alt=""
        className="size-full object-cover"
        onError={() => setAvatarFailed(true)}
      />
    ) : (
      <span className="text-[12px] font-semibold text-zinc-600" aria-hidden>
        {initial}
      </span>
    )

  async function handleLogout() {
    setAccountMenuOpen(false)
    await logout()
    onNavigate()
    navigate('/login')
  }

  const accountMenuItemClass =
    '-mx-2 flex h-7 w-[calc(100%+1rem)] items-center gap-2 rounded-[10px] px-2 text-left text-[13px] font-normal tracking-[-0.01em] text-zinc-900 transition-colors hover:bg-zinc-100/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300'

  const accountMenuBody = (
    <>
      <div className={accountMenuItemClass}>
        <span
          className={cn(
            avatarFrameClass,
            'size-4 shrink-0 outline outline-1 -outline-offset-1 outline-black/10'
          )}
        >
          {avatarUrl && !avatarFailed ? (
            <img
              src={avatarUrl}
              alt=""
              className="size-full object-cover"
              onError={() => setAvatarFailed(true)}
            />
          ) : (
            <span className="text-[10px] font-semibold text-zinc-600" aria-hidden>
              {initial}
            </span>
          )}
        </span>
        <span className="min-w-0 flex-1 truncate font-medium">{primary}</span>
      </div>
      <div className="my-1 h-px bg-zinc-200/80" aria-hidden />
      {me.capabilities?.dreamProfile ? (
        <Link
          to={
            dreamStatus.data?.has_unseen_changes
              ? '/settings/memory/dream?view=changes'
              : '/settings/memory/dream'
          }
          className={accountMenuItemClass}
          onClick={() => {
            setAccountMenuOpen(false)
            onNavigate()
          }}
        >
          <HugeiconsIcon icon={BookOpen02Icon} size={15} strokeWidth={1.6} aria-hidden />
          <span className="min-w-0 flex-1 truncate">Dream</span>
          {dreamStatus.data?.has_unseen_changes ? (
            <span
              className="ml-auto size-1.5 shrink-0 rounded-full bg-amber-500"
              role="status"
              aria-label="Dream has unseen changes"
            />
          ) : null}
        </Link>
      ) : null}
      <Link
        to="/settings/profile"
        className={accountMenuItemClass}
        onClick={() => {
          setAccountMenuOpen(false)
          onNavigate()
        }}
      >
        <HugeiconsIcon icon={Settings02Icon} size={15} strokeWidth={1.6} aria-hidden />
        Settings
      </Link>
      <button
        type="button"
        className={accountMenuItemClass}
        onClick={() => {
          void handleLogout()
        }}
      >
        <HugeiconsIcon icon={LogoutSquare01Icon} size={15} strokeWidth={1.6} aria-hidden />
        Log out
      </button>
    </>
  )

  if (collapsed) {
    return (
      <div className="flex w-full shrink-0 flex-col gap-2 px-4 pt-3 pb-1">
        <div className="relative flex h-9 items-center">
          <Popover open={accountMenuOpen} onOpenChange={setAccountMenuOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cn(
                  avatarFrameClass,
                  '-ml-0.5 size-9 outline-none focus-visible:ring-2 focus-visible:ring-zinc-400'
                )}
                aria-label="Account menu"
              >
                {avatarBody}
              </button>
            </PopoverTrigger>
            <VestrySelectionMenuContent
              align="center"
              side="top"
              sideOffset={10}
              className="pt-1 pb-1"
            >
              {accountMenuBody}
            </VestrySelectionMenuContent>
          </Popover>
        </div>
      </div>
    )
  }

  return (
    <div className="flex min-h-11 shrink-0 items-center gap-1 px-2 py-1">
      <Popover
        open={accountMenuOpen}
        onOpenChange={(open) => {
          setAccountMenuOpen(open)
          if (open) setHelpMenuOpen(false)
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            title="Account menu"
            aria-label={`Account menu (${primary})`}
            className="flex min-w-0 flex-1 items-center gap-2.5 rounded-[10px] px-2 py-1 outline-none ring-offset-[#FCFCFC] transition-colors hover:bg-zinc-200/30 focus-visible:ring-2 focus-visible:ring-zinc-400"
          >
            <span className={cn(avatarFrameClass, 'size-5')}>{avatarBody}</span>
            <span className="min-w-0 flex-1 truncate text-left text-[13px] font-medium leading-[18px] tracking-[-0.015em] text-zinc-900">
              {primary}
            </span>
          </button>
        </PopoverTrigger>
        <VestrySelectionMenuContent
          align="start"
          side="top"
          sideOffset={8}
          className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
        >
          {accountMenuBody}
        </VestrySelectionMenuContent>
      </Popover>
      <Popover
        open={helpMenuOpen}
        onOpenChange={(open) => {
          setHelpMenuOpen(open)
          if (open) setAccountMenuOpen(false)
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            title="Help"
            aria-label="Help"
            className="flex size-8 shrink-0 items-center justify-center rounded-[10px] text-zinc-500 outline-none ring-offset-[#FCFCFC] transition-colors hover:bg-zinc-200/30 hover:text-zinc-900 focus-visible:ring-2 focus-visible:ring-zinc-400"
          >
            <HugeiconsIcon icon={HelpCircleIcon} size={18} strokeWidth={1.7} aria-hidden />
          </button>
        </PopoverTrigger>
        <VestrySelectionMenuContent
          align="end"
          side="top"
          sideOffset={8}
          className="w-40 pt-1 pb-1"
        >
          <VestrySelectionMenuOption
            label="Contact us"
            selected={false}
            showCheck={false}
            icon={<HugeiconsIcon icon={BubbleChatIcon} size={15} strokeWidth={1.6} />}
            onSelect={() => {
              setHelpMenuOpen(false)
              requestBetaFeedback('help_menu')
            }}
          />
          <VestrySelectionMenuOption
            label="Docs"
            selected={false}
            showCheck={false}
            icon={<HugeiconsIcon icon={BookOpen02Icon} size={15} strokeWidth={1.6} />}
            onSelect={() => {
              setHelpMenuOpen(false)
              window.open('https://vestry-docs.vercel.app/docs', '_blank', 'noopener,noreferrer')
            }}
          />
        </VestrySelectionMenuContent>
      </Popover>
    </div>
  )
}

function NavIcon({
  icon,
  className,
  badge = false,
  active = false,
}: {
  icon: SidebarIcon
  className?: string
  badge?: boolean
  active?: boolean
}) {
  if (badge) {
    return (
      <span className="relative flex size-4 shrink-0 items-center justify-center" aria-hidden>
        <span
          className={cn(
            'absolute left-1/2 top-1/2 flex size-5 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full',
            active ? 'bg-zinc-200/80' : 'bg-zinc-100/80'
          )}
        >
          <HugeiconsIcon icon={icon} size={13} strokeWidth={1.8} className={className} />
        </span>
      </span>
    )
  }

  return (
    <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
      <HugeiconsIcon icon={icon} size={15} strokeWidth={1.6} className={className} />
    </span>
  )
}

function getMenuItemPath(item: MenuItem) {
  return item.href.split('?')[0]
}

function isSidebarItemActive({
  item,
  pathname,
  currentSessionId,
}: {
  item: MenuItem
  pathname: string
  currentSessionId: string
}) {
  if (item.activeChatRoot) {
    return pathname === '/chat' && !currentSessionId
  }
  const itemPath = getMenuItemPath(item)
  return pathname === itemPath || pathname.startsWith(`${itemPath}/`)
}

function handleSidebarItemClick({
  event,
  item,
  onNavigate,
}: {
  event: MouseEvent<HTMLAnchorElement>
  item: MenuItem
  onNavigate: () => void
}) {
  if (item.comingSoon) {
    event.preventDefault()
    return
  }
  onNavigate()
}

function SidebarNavSections({
  pathname,
  onNavigate,
  sections,
  collapsed = false,
  currentSessionId = '',
  className,
}: {
  pathname: string
  onNavigate: () => void
  sections: SidebarSection[]
  collapsed?: boolean
  currentSessionId?: string
  className?: string
}) {
  return (
    <div
      className={cn(
        'flex shrink-0 flex-col gap-4 pb-1 pt-3',
        collapsed ? 'px-4' : 'px-2',
        className
      )}
    >
      {sections.map((section, sectionIndex) => (
        <div
          key={section.title ?? `sidebar-block-${sectionIndex}-${section.items[0]?.href}`}
          className="w-full"
        >
          {section.title ? (
            <div
              className={cn(
                'mb-2.5 flex h-4 items-center px-2',
                collapsed && 'w-9 justify-center px-0'
              )}
            >
              {collapsed ? (
                <span className="block h-px w-4 rounded-full bg-zinc-300/80" aria-hidden />
              ) : (
                <h3 className="globalnav-sidebar-section-title !mb-0 overflow-hidden whitespace-nowrap">
                  {section.title}
                </h3>
              )}
            </div>
          ) : null}
          <ul className="flex flex-col gap-0">
            {section.items.map((item) => {
              const isActive = isSidebarItemActive({ item, pathname, currentSessionId })
              return (
                <li key={item.href} className="relative h-8">
                  <Link
                    to={item.href}
                    title={collapsed ? item.text : undefined}
                    aria-label={collapsed ? item.text : undefined}
                    className={cn(
                      'flex min-h-8 select-none items-center gap-2 rounded-[10px] py-1 text-[13px] font-medium transition-colors duration-150',
                      !collapsed && '-ml-0.5 pr-2 pl-2.5',
                      collapsed && 'absolute -left-0.5 size-8 justify-center gap-0 px-0 py-0',
                      isActive
                        ? 'bg-zinc-200/50 text-zinc-900'
                        : 'text-zinc-600 hover:bg-zinc-200/30 hover:text-zinc-900',
                      item.comingSoon && 'cursor-not-allowed opacity-40 hover:bg-transparent'
                    )}
                    onClick={(e) => {
                      handleSidebarItemClick({
                        event: e,
                        item,
                        onNavigate,
                      })
                    }}
                  >
                    <NavIcon
                      icon={item.icon}
                      badge={item.iconBadge}
                      active={isActive}
                      className={cn(
                        isActive
                          ? 'text-zinc-900'
                          : item.iconBadge
                            ? 'text-zinc-400'
                            : 'text-zinc-600',
                        item.comingSoon && 'text-zinc-500'
                      )}
                    />
                    <span
                      className={cn(
                        'min-w-0 flex-1 truncate transition-opacity duration-150',
                        collapsed && 'hidden'
                      )}
                    >
                      {item.text}
                    </span>
                    {!collapsed && item.badgeCount ? (
                      <span
                        className={cn(
                          'inline-flex h-5 items-center justify-center rounded-full bg-zinc-200 text-center text-[10px] font-medium leading-none tabular-nums text-zinc-700',
                          item.badgeCount < 10 ? 'w-5' : 'min-w-5 px-1.5'
                        )}
                      >
                        {item.badgeCount > 99 ? '99+' : item.badgeCount}
                      </span>
                    ) : null}
                  </Link>
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </div>
  )
}

const TOPBAR_TICK_PERCENT_FORMAT = {
  style: 'percent' as const,
  maximumFractionDigits: 2,
  minimumFractionDigits: 2,
  signDisplay: 'never' as const,
}

const TICKER_ROTATE_INTERVAL = 5000 // 5 seconds

type TickerRow = any

function useHeaderMarketTicker(marketData?: MarketDataResponse | null) {
  const [tickerIndex, setTickerIndex] = useState(0)

  const allTickerItems = useMemo((): TickerRow[] => {
    if (!marketData) return []
    return [
      ...marketData.indices.map((m) => ({
        label: m.label,
        change: m.change_percent,
        trend: m.trend,
      })),
      ...marketData.crypto.map((m) => ({
        label: m.label,
        change: m.change_percent,
        trend: m.trend,
      })),
      ...marketData.fx_rates.map((m) => ({
        label: m.label,
        change: m.change_percent,
        trend: m.trend,
      })),
    ]
  }, [marketData])

  const tickerCountRef = useRef(allTickerItems.length)
  tickerCountRef.current = allTickerItems.length

  const safeIndex = allTickerItems.length > 0 ? tickerIndex % allTickerItems.length : 0

  useEffect(() => {
    const interval = setInterval(() => {
      setTickerIndex((prev) => {
        const count = tickerCountRef.current
        if (count <= 1) return 0
        return (prev + 1) % count
      })
    }, TICKER_ROTATE_INTERVAL)
    return () => clearInterval(interval)
  }, [])

  return { allTickerItems, safeIndex }
}

function AppLayoutTopBar({
  currentDate,
  env,
  marketLoading,
  allTickerItems,
  safeIndex,
  onOpenMobileMenu,
}: {
  currentDate: string
  env: ReturnType<typeof useEnvironmentContext>
  marketLoading: boolean
  allTickerItems: TickerRow[]
  safeIndex: number
  onOpenMobileMenu: () => void
}) {
  const row = allTickerItems[safeIndex]

  return (
    <header className="relative flex h-9 w-full min-w-0 select-none items-center justify-between rounded-[10px] border border-zinc-200/50 bg-white/80 pl-4 pr-4 shadow-[0_1px_2px_rgba(0,0,0,0.025),0_3px_8px_-5px_rgba(0,0,0,0.06)] backdrop-blur-md">
      <div className="relative z-10 flex min-w-0 flex-1 items-center gap-4">
        {/* Mobile toggle */}
        <button
          type="button"
          className="p-1 text-zinc-600 transition-colors hover:text-zinc-900 md:hidden"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
        >
          <HugeiconsIcon icon={Menu01Icon} size={15} strokeWidth={1.6} aria-hidden />
        </button>

        <div className="hidden flex-row items-center gap-2 text-[11px] leading-tight md:flex">
          <span className="font-medium text-zinc-900">{currentDate}</span>
          {(env.city || env.temperature != null) && (
            <span className="flex items-center gap-1.5 text-zinc-400">
              {env.city}
              {env.temperature != null && env.weatherCode && (
                <>
                  {env.city && <span className="opacity-40">·</span>}
                  <span className="inline-flex items-center gap-1">
                    <WeatherIcon code={env.weatherCode} />
                    <span className="inline-flex items-baseline gap-0 leading-none">
                      <NumberFlow
                        value={env.temperature ?? 0}
                        locales="en-HK"
                        format={{ maximumFractionDigits: 0, minimumFractionDigits: 0 }}
                        className="tabular-nums"
                      />
                      <span>°</span>
                    </span>
                  </span>
                </>
              )}
            </span>
          )}
        </div>
      </div>

      <div className="relative z-0 flex shrink-0 items-center">
        {marketLoading ? (
          <span className="text-[11px] text-zinc-400">Loading market data...</span>
        ) : row ? (
          <div className="flex items-baseline gap-1.5 text-[11px]">
            <span className="text-zinc-600">{row.label}</span>
            <span
              className={cn(
                'inline-flex items-baseline gap-0 font-medium',
                row.trend === 'up' ? 'text-emerald-600' : 'text-red-600'
              )}
            >
              {row.change == null || !Number.isFinite(row.change) ? (
                <span className="tabular-nums">—</span>
              ) : (
                <>
                  <span className="tabular-nums">{row.change >= 0 ? '+' : '−'}</span>
                  <NumberFlow
                    value={Math.abs(row.change) / 100}
                    locales="en-HK"
                    format={TOPBAR_TICK_PERCENT_FORMAT}
                    className="tabular-nums"
                  />
                  <span aria-hidden>{row.trend === 'up' ? ' ↑' : ' ↓'}</span>
                </>
              )}
            </span>
          </div>
        ) : null}
      </div>
    </header>
  )
}

type DesktopSidebarPeekApi = {
  open: () => void
  scheduleClose: () => void
  close: () => void
}

/**
 * Isolated peek layer: open/close state lives here so hover does not re-render
 * AppLayout + Outlet (the main source of previous jank).
 */
function DesktopSidebarPeek({
  apiRef,
  sidebarWidth,
  pathname,
  sections,
  onNavigate,
  marketData,
  marketLoading,
}: {
  apiRef: MutableRefObject<DesktopSidebarPeekApi | null>
  sidebarWidth: number
  pathname: string
  sections: SidebarSection[]
  onNavigate: () => void
  marketData?: MarketDataResponse | null
  marketLoading: boolean
}) {
  const [open, setOpen] = useState(false)
  const [mounted, setMounted] = useState(false)
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const globalSearchOpenRef = useRef(false)

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current == null) return
    clearTimeout(closeTimerRef.current)
    closeTimerRef.current = null
  }, [])

  const openPeek = useCallback(() => {
    if (globalSearchOpenRef.current) return
    clearCloseTimer()
    setMounted(true)
    setOpen(true)
  }, [clearCloseTimer])

  const closePeek = useCallback(() => {
    clearCloseTimer()
    setOpen(false)
  }, [clearCloseTimer])

  const scheduleClosePeek = useCallback(() => {
    clearCloseTimer()
    closeTimerRef.current = setTimeout(() => {
      setOpen(false)
      closeTimerRef.current = null
    }, SIDEBAR_PEEK_CLOSE_MS)
  }, [clearCloseTimer])

  const handleGlobalSearchOpenChange = useCallback(
    (nextOpen: boolean) => {
      globalSearchOpenRef.current = nextOpen
      if (nextOpen) closePeek()
    },
    [closePeek]
  )

  useEffect(() => {
    apiRef.current = {
      open: openPeek,
      scheduleClose: scheduleClosePeek,
      close: closePeek,
    }
    return () => {
      apiRef.current = null
    }
  }, [apiRef, openPeek, scheduleClosePeek, closePeek])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') closePeek()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, closePeek])

  useEffect(() => () => clearCloseTimer(), [clearCloseTimer])

  return (
    <>
      <div
        aria-hidden
        data-app-sidebar-peek-trigger
        className="electron-no-drag pointer-events-auto fixed bottom-0 left-0 z-[246] hidden md:block"
        style={{
          top: 'max(env(titlebar-area-height, 40px), 40px)',
          width: SIDEBAR_PEEK_EDGE_PX,
        }}
        onPointerEnter={openPeek}
        onPointerLeave={scheduleClosePeek}
      />
      <button
        type="button"
        tabIndex={-1}
        aria-label="Dismiss navigation"
        aria-hidden={!open}
        className={cn(
          'electron-no-drag fixed inset-0 z-[245] hidden bg-black/20 md:block',
          'transition-opacity duration-150 ease-out',
          open ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        )}
        onClick={closePeek}
        onPointerEnter={scheduleClosePeek}
      />
      <aside
        data-app-sidebar-peek
        aria-label="Navigation"
        aria-hidden={!open}
        style={{
          ['--app-sidebar-width' as string]: `${sidebarWidth}px`,
          top: 'calc(max(env(titlebar-area-height, 40px), 40px) + 6px)',
          width: 'min(var(--app-sidebar-width), calc(100vw - 28px))',
          contain: 'layout paint style',
          willChange: open ? 'transform' : 'auto',
        }}
        className={cn(
          'electron-no-drag fixed bottom-2 left-2 z-[250] hidden flex-col overflow-hidden rounded-[12px] border border-zinc-200/80 bg-white md:flex',
          'shadow-[0_8px_28px_rgba(0,0,0,0.12)]',
          'transition-transform duration-150 ease-out',
          open
            ? 'pointer-events-auto translate-x-0'
            : 'pointer-events-none -translate-x-[calc(100%+0.75rem)]'
        )}
        onPointerEnter={openPeek}
        onPointerLeave={scheduleClosePeek}
      >
        <div className="flex h-full min-h-0 w-full min-w-0 flex-col pb-2">
          <div className="shrink-0 px-2 pt-3">
            <AppGlobalSearch
              marketData={marketData}
              marketLoading={marketLoading}
              onDialogOpenChange={handleGlobalSearchOpenChange}
            />
          </div>
          {mounted ? (
            <SidebarNavSections
              pathname={pathname}
              onNavigate={onNavigate}
              sections={sections}
              collapsed={false}
              className="pt-2"
            />
          ) : null}
        </div>
      </aside>
    </>
  )
}

export function AppLayout({ marketData, marketLoading = false }: AppLayoutProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [sidebarWidth, setSidebarWidth] = useState(readStoredSidebarWidth)
  const [sidebarResizing, setSidebarResizing] = useState(false)
  const [chatSessionApi, setChatSessionApi] = useState<ChatSessionPanelApi | null>(null)
  const [chatGroupMode, setChatGroupMode] = useState<ChatSessionGroupMode>('date')
  const [chatDateFilter, setChatDateFilter] = useState<ChatSessionDateFilter>('all')
  const [chatTagFilter, setChatTagFilter] = useState('all')
  const [chatListCollapsed, setChatListCollapsed] = useState(false)
  const sidebarResizeStartRef = useRef<{ startX: number; startWidth: number } | null>(null)
  /** Live width during drag — updated without React so Outlet does not re-render. */
  const liveSidebarWidthRef = useRef(sidebarWidth)
  const appliedSidebarWidthRef = useRef(sidebarWidth)
  const sidebarElRef = useRef<HTMLElement | null>(null)
  const sidebarResizeRafRef = useRef(0)
  const sidebarPeekApiRef = useRef<DesktopSidebarPeekApi | null>(null)
  const location = useLocation()
  const navigate = useNavigate()
  const profileTimezone = useProfileTimezone()
  const currentDateKey = useLocalDateKey(profileTimezone)
  const currentDate = useMemo(() => formatLongLocalDateKey(currentDateKey), [currentDateKey])
  const env = useEnvironmentContext()
  const { allTickerItems, safeIndex } = useHeaderMarketTicker(marketData)
  const isDesktopShell =
    isLocalAppMode() || (typeof window !== 'undefined' && Boolean(window.vestryDesktop))
  const titlebarGeometry = useElectronTitlebarGeometry(isDesktopShell)
  const unreadAutomationRunCountQuery = useUnreadAutomationRunCount()
  const unreadAutomationRunCount = unreadAutomationRunCountQuery.data ?? 0
  const sidebarSections = useMemo(
    () =>
      buildSidebarSections({
        unreadAutomationRuns: unreadAutomationRunCount,
      }),
    [unreadAutomationRunCount]
  )

  const toggleMobileMenu = useCallback(() => {
    setMobileMenuOpen((prev) => !prev)
  }, [])

  const closeMobileMenu = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  const handlePrimaryNavigate = useCallback(() => {
    setMobileMenuOpen(false)
    sidebarPeekApiRef.current?.close()
  }, [])

  const handleFallbackChatNavigate = useCallback(
    (to: string) => {
      navigate(to)
    },
    [navigate]
  )

  const handleSidebarAutomationSelect = useCallback(
    (automationId: string) => {
      handleFallbackChatNavigate(`/automations/${automationId}`)
    },
    [handleFallbackChatNavigate]
  )

  const handleSidebarSessionSelect = useCallback(
    async (sessionId: string) => {
      setMobileMenuOpen(false)
      sidebarPeekApiRef.current?.close()
      if (location.pathname === '/chat' && chatSessionApi) {
        await chatSessionApi.onSessionSelect(sessionId)
        return
      }
      navigate(`/chat?session=${encodeURIComponent(sessionId)}`)
    },
    [chatSessionApi, location.pathname, navigate]
  )

  const handleSidebarNewSession = useCallback(() => {
    setMobileMenuOpen(false)
    sidebarPeekApiRef.current?.close()
    if (location.pathname === '/chat' && chatSessionApi) {
      chatSessionApi.onNewSession()
      return
    }
    navigate('/chat?new=1')
  }, [chatSessionApi, location.pathname, navigate])

  const handleSidebarSessionDeleted = useCallback(
    (sessionId: string) => {
      chatSessionApi?.onSessionDeleted?.(sessionId)
    },
    [chatSessionApi]
  )

  // Close sheet on navigation (Biome’s deps rule misfires here: we intentionally key off pathname).
  // biome-ignore lint/correctness/useExhaustiveDependencies: sync drawer with route changes
  useEffect(() => {
    setMobileMenuOpen(false)
  }, [location.pathname])

  const layoutOutletContext = useMemo<AppLayoutChatOutletContext>(
    () => ({
      marketData,
      marketLoading,
      setChatSessionApi,
    }),
    [marketData, marketLoading]
  )

  const activeSidebarSessionId =
    location.pathname === '/chat' ? (chatSessionApi?.sessionId ?? '') : ''

  const chatListHeader = useMemo(
    () => (
      <div className="flex h-7 shrink-0 items-center gap-1 px-1.5" data-chat-list-header>
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded-[8px] px-1 py-1 text-left outline-none transition-colors hover:text-zinc-900 focus-visible:ring-2 focus-visible:ring-zinc-400"
          aria-label={chatListCollapsed ? 'Expand chats' : 'Collapse chats'}
          aria-controls="app-sidebar-chat-list"
          aria-expanded={!chatListCollapsed}
          onClick={() => setChatListCollapsed((collapsed) => !collapsed)}
        >
          <h3 className="globalnav-sidebar-section-title !mb-0 overflow-hidden whitespace-nowrap">
            Chats
          </h3>
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={12}
            strokeWidth={1.8}
            className={cn(
              'shrink-0 text-zinc-400 opacity-0 transition-[transform,opacity] duration-150 group-hover/chat-list:opacity-100 group-focus-within/chat-list:opacity-100',
              chatListCollapsed && '-rotate-90'
            )}
            aria-hidden
          />
        </button>
        <ChatListControlsPopover
          groupMode={chatGroupMode}
          dateFilter={chatDateFilter}
          tagFilter={chatTagFilter}
          onGroupModeChange={setChatGroupMode}
          onDateFilterChange={setChatDateFilter}
          onTagFilterChange={setChatTagFilter}
        />
        <button
          type="button"
          aria-label="Start new chat session"
          className="flex size-6 shrink-0 items-center justify-center bg-transparent text-zinc-500 opacity-0 outline-none transition-[color,opacity] hover:text-zinc-900 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-zinc-400 group-hover/chat-list:opacity-100 group-focus-within/chat-list:opacity-100"
          onClick={handleSidebarNewSession}
        >
          <HugeiconsIcon icon={PencilEdit02Icon} size={15} strokeWidth={1.6} aria-hidden />
        </button>
      </div>
    ),
    [chatDateFilter, chatGroupMode, chatListCollapsed, chatTagFilter, handleSidebarNewSession]
  )

  const toggleSidebarCollapsed = useCallback(() => {
    sidebarPeekApiRef.current?.close()
    setSidebarCollapsed((prev) => !prev)
  }, [])

  useEffect(() => {
    if (sidebarResizing) return
    liveSidebarWidthRef.current = sidebarWidth
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(sidebarWidth))
    } catch {
      /* ignore unavailable storage */
    }
  }, [sidebarWidth, sidebarResizing])

  const applyLiveSidebarWidth = useCallback((width: number) => {
    liveSidebarWidthRef.current = width
    if (appliedSidebarWidthRef.current === width) return
    appliedSidebarWidthRef.current = width
    sidebarElRef.current?.style.setProperty('--app-sidebar-width', `${width}px`)
  }, [])

  useEffect(() => {
    if (!sidebarResizing) return

    const previousCursor = document.body.style.cursor
    const previousUserSelect = document.body.style.userSelect
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    applyLiveSidebarWidth(liveSidebarWidthRef.current)

    const flushSidebarWidth = () => {
      sidebarResizeRafRef.current = 0
      applyLiveSidebarWidth(liveSidebarWidthRef.current)
    }

    const handlePointerMove = (event: globalThis.PointerEvent) => {
      const start = sidebarResizeStartRef.current
      if (!start) return
      const next = clampSidebarWidth(start.startWidth + event.clientX - start.startX)
      liveSidebarWidthRef.current = next
      if (sidebarResizeRafRef.current !== 0) return
      sidebarResizeRafRef.current = window.requestAnimationFrame(flushSidebarWidth)
    }

    const stopResize = () => {
      if (sidebarResizeRafRef.current !== 0) {
        window.cancelAnimationFrame(sidebarResizeRafRef.current)
        sidebarResizeRafRef.current = 0
      }
      const committed = liveSidebarWidthRef.current
      applyLiveSidebarWidth(committed)
      sidebarResizeStartRef.current = null
      setAppSidebarResizing(false)
      setSidebarWidth(committed)
      setSidebarResizing(false)
    }

    window.addEventListener('pointermove', handlePointerMove, { passive: true })
    window.addEventListener('pointerup', stopResize)
    window.addEventListener('pointercancel', stopResize)

    return () => {
      if (sidebarResizeRafRef.current !== 0) {
        window.cancelAnimationFrame(sidebarResizeRafRef.current)
        sidebarResizeRafRef.current = 0
      }
      document.body.style.cursor = previousCursor
      document.body.style.userSelect = previousUserSelect
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', stopResize)
      window.removeEventListener('pointercancel', stopResize)
    }
  }, [applyLiveSidebarWidth, sidebarResizing])

  const beginSidebarResize = useCallback(
    (event: PointerEvent<HTMLButtonElement>) => {
      if (sidebarCollapsed) return
      event.preventDefault()
      liveSidebarWidthRef.current = sidebarWidth
      appliedSidebarWidthRef.current = sidebarWidth
      setAppSidebarResizing(true)
      sidebarResizeStartRef.current = {
        startX: event.clientX,
        startWidth: sidebarWidth,
      }
      setSidebarResizing(true)
    },
    [sidebarCollapsed, sidebarWidth]
  )

  useEffect(() => () => setAppSidebarResizing(false), [])

  const handleSidebarResizeKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>) => {
      if (sidebarCollapsed) return

      if (event.key === 'Home') {
        event.preventDefault()
        setSidebarWidth(SIDEBAR_MIN_WIDTH)
        return
      }

      if (event.key === 'End') {
        event.preventDefault()
        setSidebarWidth(SIDEBAR_MAX_WIDTH)
        return
      }

      const delta = event.shiftKey ? 24 : 12
      if (event.key === 'ArrowLeft') {
        event.preventDefault()
        setSidebarWidth((width) => clampSidebarWidth(width - delta))
      }
      if (event.key === 'ArrowRight') {
        event.preventDefault()
        setSidebarWidth((width) => clampSidebarWidth(width + delta))
      }
    },
    [sidebarCollapsed]
  )

  // Prefer live ref while dragging so incidental AppLayout re-renders (ticker,
  // auth) do not snap width back to the pre-drag React state.
  const sidebarStyle = {
    '--app-sidebar-width': `${sidebarResizing ? liveSidebarWidthRef.current : sidebarWidth}px`,
    ...(sidebarResizing ? { contain: 'layout paint style' } : {}),
  } as CSSProperties

  const mainColumnStyle: CSSProperties | undefined = isDesktopShell
    ? {
        paddingLeft: sidebarCollapsed ? DESKTOP_SHELL_GUTTER_PX : 0,
        transition: sidebarResizing ? undefined : `padding-left ${SIDEBAR_TOGGLE_MS}ms ease-in-out`,
      }
    : undefined
  const toolbarRowStyle: CSSProperties | undefined = isDesktopShell
    ? {
        paddingLeft: sidebarCollapsed ? titlebarGeometry.toolbarClearPx : 0,
        transition: sidebarResizing ? undefined : `padding-left ${SIDEBAR_TOGGLE_MS}ms ease-in-out`,
      }
    : undefined

  if (location.pathname === '/onboarding') {
    return (
      <div
        className="relative flex h-screen w-full flex-col overflow-hidden bg-[#f7f7f6] text-zinc-900 font-sans"
        data-onboarding-focus-layout
      >
        <main className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
          <StableLayoutOutlet context={layoutOutletContext} />
        </main>
      </div>
    )
  }

  return (
    <div className="relative flex h-screen w-full overflow-hidden bg-[#FCFCFC] text-zinc-900 font-sans">
      {isDesktopShell ? (
        /* Titlebar chrome above the main content. Drag only the
           traffic-light gutter — never the toggle/navigation controls.
           Horizontal positions come from titlebarGeometry. */
        <div className="electron-titlebar-h pointer-events-none absolute inset-x-0 top-0 z-[400] hidden md:block">
          <div
            aria-hidden
            className="electron-drag-region pointer-events-auto absolute inset-y-0 left-0"
            style={{ width: Math.max(0, titlebarGeometry.toggleLeftPx) }}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!sidebarCollapsed}
            style={{ left: titlebarGeometry.toggleLeftPx }}
            onClick={toggleSidebarCollapsed}
            onPointerEnter={() => {
              if (sidebarCollapsed) sidebarPeekApiRef.current?.open()
            }}
            onPointerLeave={() => {
              if (sidebarCollapsed) sidebarPeekApiRef.current?.scheduleClose()
            }}
            className="electron-no-drag electron-titlebar-toggle-pos pointer-events-auto absolute z-[1] size-8 rounded-[9px] bg-transparent text-zinc-500 hover:bg-zinc-200/50 hover:text-zinc-900 aria-expanded:bg-transparent aria-expanded:text-zinc-500"
          >
            <HugeiconsIcon
              icon={sidebarCollapsed ? LayoutAlignLeftIcon : LayoutAlignRightIcon}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
          <div
            className="electron-no-drag electron-titlebar-toggle-pos pointer-events-auto absolute z-[1]"
            style={{ left: titlebarGeometry.navigationLeftPx }}
          >
            <DesktopNavigationControls />
          </div>
        </div>
      ) : null}
      {isDesktopShell && sidebarCollapsed ? (
        <DesktopSidebarPeek
          apiRef={sidebarPeekApiRef}
          sidebarWidth={sidebarWidth}
          pathname={location.pathname}
          sections={sidebarSections}
          onNavigate={handlePrimaryNavigate}
          marketData={marketData}
          marketLoading={marketLoading}
        />
      ) : null}
      {/* ==========================================
          SIDEBAR (Persistent on Desktop, Drawer on Mobile)
          ========================================== */}

      {/* Mobile scrim — button so keyboard users can dismiss */}
      <button
        type="button"
        aria-label="Close navigation"
        className={cn(
          'fixed inset-0 z-40 bg-black/20 backdrop-blur-sm transition-opacity md:hidden',
          mobileMenuOpen ? 'visible opacity-100' : 'pointer-events-none invisible opacity-0'
        )}
        onClick={closeMobileMenu}
      />

      <div className="flex min-h-0 min-w-0 flex-1">
        <aside
          ref={sidebarElRef}
          data-app-sidebar
          style={sidebarStyle}
          className={cn(
            // z-50: mobile drawer above scrim; md:z-0: flex sibling must not stack above main (static flex items still use z-index)
            'fixed inset-y-0 left-0 z-50 flex w-[min(var(--app-sidebar-width),calc(100vw-28px))] flex-col overflow-hidden bg-[#FCFCFC] transition-[width,transform] ease-in-out md:static md:z-0 md:translate-x-0 md:relative',
            isDesktopShell ? 'pt-14 md:pt-0' : 'pt-14',
            // Desktop shell: collapse means fully hidden (Linear-style); web keeps the icon rail.
            sidebarCollapsed
              ? isDesktopShell
                ? 'md:w-0'
                : 'md:w-[65px]'
              : 'md:w-[var(--app-sidebar-width)]',
            sidebarResizing ? 'transition-transform md:transition-none' : 'duration-300',
            mobileMenuOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
          )}
        >
          {isDesktopShell ? (
            /* Height spacer only — do not mark as drag; a sidebar drag strip
               overlaps the absolute toggle and steals Electron clicks. */
            <div className="electron-titlebar-h relative hidden w-full shrink-0 md:block" />
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!sidebarCollapsed}
            onClick={toggleSidebarCollapsed}
            className={cn(
              'electron-no-drag absolute z-[110] hidden bg-transparent text-zinc-500 hover:bg-transparent hover:text-zinc-900 aria-expanded:bg-transparent aria-expanded:text-zinc-500 dark:hover:bg-transparent md:inline-flex',
              isDesktopShell && 'md:hidden',
              'left-3 top-2.5 size-10 rounded-[10px]'
            )}
          >
            <HugeiconsIcon
              icon={sidebarCollapsed ? LayoutAlignLeftIcon : LayoutAlignRightIcon}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
          <button
            type="button"
            disabled={sidebarCollapsed}
            aria-label="Resize navigation sidebar"
            title="Resize navigation sidebar"
            onPointerDown={beginSidebarResize}
            onKeyDown={handleSidebarResizeKeyDown}
            className={cn(
              'electron-no-drag group absolute inset-y-0 right-0 z-[120] hidden w-2.5 cursor-col-resize touch-none outline-none md:block',
              'focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#FCFCFC]',
              sidebarCollapsed && 'pointer-events-none opacity-0',
              sidebarResizing && 'cursor-col-resize'
            )}
          >
            <span
              className={cn(
                'pointer-events-none absolute inset-y-14 right-0 w-px rounded-full bg-transparent transition-colors duration-150',
                'group-hover:bg-zinc-300 group-focus-visible:bg-zinc-400',
                sidebarResizing && 'bg-zinc-400'
              )}
              aria-hidden
            />
          </button>
          <div
            className={cn(
              'flex h-full min-h-0 w-full min-w-0 flex-col pb-1',
              // Desktop shell: keep content at natural width so collapsing
              // clips it like a curtain instead of squishing labels.
              isDesktopShell &&
                'md:w-[var(--app-sidebar-width)] md:min-w-[var(--app-sidebar-width)]'
            )}
          >
            {/* Collapsed desktop: nav lives in DesktopSidebarPeek only. */}
            {!(isDesktopShell && sidebarCollapsed) ? (
              <>
                <div
                  className={cn(
                    'shrink-0 pt-3',
                    sidebarCollapsed && !isDesktopShell ? 'px-4' : 'px-2'
                  )}
                >
                  <AppGlobalSearch
                    marketData={marketData}
                    marketLoading={marketLoading}
                    collapsed={sidebarCollapsed && !isDesktopShell}
                  />
                </div>
                <SidebarNavSections
                  pathname={location.pathname}
                  onNavigate={handlePrimaryNavigate}
                  sections={sidebarSections}
                  collapsed={sidebarCollapsed && !isDesktopShell}
                  currentSessionId={activeSidebarSessionId}
                  className="pt-2"
                />
                {!(sidebarCollapsed && !isDesktopShell) ? (
                  <div className="group/chat-list flex min-h-0 flex-1 flex-col px-2">
                    <StableChatSessionSidebar
                      variant="embedded"
                      groupMode={chatGroupMode}
                      dateFilter={chatDateFilter}
                      tagFilter={chatTagFilter}
                      currentSessionId={activeSidebarSessionId}
                      refreshTrigger={
                        (chatSessionApi?.sessionRefreshTrigger ?? 0) +
                        unreadAutomationRunCountQuery.dataUpdatedAt
                      }
                      ordinaryListCollapsed={chatListCollapsed}
                      ordinaryHeader={chatListHeader}
                      onSessionSelect={handleSidebarSessionSelect}
                      onNewSession={handleSidebarNewSession}
                      onSessionDeleted={handleSidebarSessionDeleted}
                      onSessionArchived={handleSidebarSessionDeleted}
                      onAutomationSelect={handleSidebarAutomationSelect}
                    />
                  </div>
                ) : null}
                <SidebarProfileFooter
                  collapsed={sidebarCollapsed && !isDesktopShell}
                  onNavigate={handlePrimaryNavigate}
                />
              </>
            ) : null}
          </div>
        </aside>

        {/* ==========================================
          MAIN CONTENT AREA (Outlet)
          ========================================== */}
        <div
          style={mainColumnStyle}
          className="relative z-0 flex min-h-0 min-w-0 flex-1 flex-col bg-[#FCFCFC] pr-2 pb-2 md:z-10"
        >
          {/* TopBar below titlebar chrome (z-400). Shell is pointer-events-none
              so it never covers the toggle; chips/drag-gap re-enable hits. */}
          <div
            className={cn(
              'relative z-40 shrink-0 overflow-visible pb-0',
              isDesktopShell ? 'pointer-events-none pt-[5px] md:z-[310]' : 'pt-2.5 md:z-[100]'
            )}
          >
            <div
              style={toolbarRowStyle}
              className={cn(
                'flex w-full min-w-0 flex-row items-center',
                isDesktopShell ? 'mb-1' : 'mb-3.5'
              )}
            >
              <div className="electron-no-drag pointer-events-auto flex min-w-0 w-full max-w-[479px] shrink-0 items-center">
                <AppLayoutTopBar
                  currentDate={currentDate}
                  env={env}
                  marketLoading={marketLoading}
                  allTickerItems={allTickerItems}
                  safeIndex={safeIndex}
                  onOpenMobileMenu={toggleMobileMenu}
                />
              </div>
              <div data-app-toolbar-spacer className="hidden min-w-3 flex-1 items-center md:flex">
                <div
                  className={cn(
                    'h-9 min-w-3 w-full',
                    isDesktopShell && 'pointer-events-auto electron-drag-region'
                  )}
                />
              </div>
              <AppLayoutSpendToolbar className="electron-no-drag pointer-events-auto relative hidden h-9 w-auto min-w-0 shrink-0 md:flex" />
            </div>
          </div>

          <div
            className={cn(
              'flex min-h-0 min-w-0 flex-1 flex-col overflow-visible',
              sidebarResizing && 'pointer-events-none'
            )}
          >
            <main className="relative flex min-h-0 flex-1 overflow-hidden rounded-[10px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.05),0_5px_14px_-4px_rgba(0,0,0,0.14)]">
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                <StableLayoutOutlet context={layoutOutletContext} />
              </div>
            </main>
          </div>
          <PerformanceMonitor />
        </div>
      </div>
    </div>
  )
}
