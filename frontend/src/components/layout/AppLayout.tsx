import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useAdminAuth } from '@/contexts/AdminAuthContext'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { ChatSessionSidebar } from '@/pages/ChatPage/ChatSessionSidebar'
import { WeatherIcon } from '@/pages/ChatPage/ContextBar'
import { useEnvironmentContext } from '@/pages/ChatPage/useEnvironmentContext'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import {
  Activity03Icon,
  Bookmark02Icon,
  Calendar03Icon,
  ChartHistogramIcon,
  CreditCardChangeIcon,
  File02Icon,
  Home03Icon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  Layers02Icon,
  LeftToRightListBulletIcon,
  Menu01Icon,
  MoreHorizontalIcon,
  PencilEdit02Icon,
  PieChart03Icon,
  Search01Icon,
  Task01Icon,
  TransactionHistoryIcon,
  WalletCardsIcon,
  WalletDone02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import NumberFlow from '@number-flow/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import '@/components/ui/GlobalNav.css'
import { AppLayoutSpendToolbar } from '@/components/layout/AppLayoutSpendToolbar'
import type {
  AppLayoutChatOutletContext,
  ChatSessionPanelApi,
} from '@/components/layout/appLayoutChatOutletContext'

type SidebarIcon = any

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
  /** Active only for exact `/chat` (not `/chat/reports`, etc.) */
  activeChatRoot?: boolean
  /** Semantic pick for finance / quant workflows (Hugeicons icon object). */
  icon: SidebarIcon
}

type SidebarSection = {
  /** Omit for a label-free block (e.g. Ask Vestry links before Core Ledger) */
  title?: string
  items: MenuItem[]
}

interface AppLayoutProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

/** Ask Vestry (no section label); Core Ledger (Overview + ledger surfaces); config; quant */
function buildSidebarSections({ showMemory }: { showMemory: boolean }): SidebarSection[] {
  const configurationItems: MenuItem[] = [
    { text: 'Categories', href: '/categories', icon: Layers02Icon },
    { text: 'Budgeting', href: '/budgeting', icon: ChartHistogramIcon },
    { text: 'Savings', href: '/savings', icon: WalletDone02Icon },
    { text: 'Skills', href: '/skills', icon: File02Icon },
  ]
  if (showMemory) {
    // Current-user memory entry; backend scopes records through the signed user session.
    configurationItems.push({ text: 'Memory', href: '/memory', icon: Bookmark02Icon })
  }
  return [
    {
      items: [
        {
          text: 'Ask Vestry',
          href: '/chat?new=1',
          icon: PencilEdit02Icon,
          activeChatRoot: true,
        },
        { text: 'Agent Reports', href: '/chat/reports', comingSoon: true, icon: Task01Icon },
      ],
    },
    {
      title: 'Core Ledger',
      items: [
        { text: 'Overview', href: '/quant', icon: Home03Icon },
        { text: 'Transactions', href: '/transactions', icon: LeftToRightListBulletIcon },
        { text: 'Accounts', href: '/accounts', icon: WalletCardsIcon },
        { text: 'Subscriptions', href: '/subscriptions', icon: Calendar03Icon },
        { text: 'Installments', href: '/installments', icon: CreditCardChangeIcon },
      ],
    },
    {
      title: 'Configuration',
      items: configurationItems,
    },
    {
      title: 'Quant & Research',
      items: [
        {
          text: 'Portfolio Analysis',
          href: '/quant/portfolio',
          comingSoon: true,
          icon: PieChart03Icon,
        },
        { text: 'Risk Metrics', href: '/quant/risk', comingSoon: true, icon: Activity03Icon },
      ],
    },
  ]
}

function SidebarProfileFooter({
  collapsed,
  onNavigate,
  onToggleChatHistory,
  chatHistoryOpen,
}: {
  collapsed: boolean
  onNavigate: () => void
  onToggleChatHistory: () => void
  chatHistoryOpen: boolean
}) {
  const { me, logout, status } = useUserAuth()
  const navigate = useNavigate()
  const [avatarFailed, setAvatarFailed] = useState(false)
  const [accountMenuOpen, setAccountMenuOpen] = useState(false)

  const avatarUrl = me?.avatarUrl?.trim() ?? ''

  useEffect(() => {
    setAvatarFailed(false)
  }, [avatarUrl])

  if (status === 'loading' || !me?.authenticated) return null

  const primary = (me.displayName?.trim() || me.username || 'Account').slice(0, 120)
  const subtitle = me.username ? `@${me.username}` : ''
  const initial = (me.displayName?.trim() || me.username || '?').slice(0, 1).toUpperCase()

  async function handleLogout() {
    setAccountMenuOpen(false)
    await logout()
    onNavigate()
    navigate('/login')
  }

  const accountMenuBody = (
    <div className="flex flex-col gap-0.5 p-1">
      <Link
        to="/profile"
        className="rounded-md px-2 py-1.5 text-[13px] text-zinc-800 hover:bg-zinc-100"
        onClick={() => {
          setAccountMenuOpen(false)
          onNavigate()
        }}
      >
        Profile
      </Link>
      <button
        type="button"
        className={cn(
          'flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-zinc-100',
          chatHistoryOpen ? 'bg-zinc-100 text-zinc-900' : 'text-zinc-800'
        )}
        aria-pressed={chatHistoryOpen}
        onClick={() => {
          setAccountMenuOpen(false)
          onNavigate()
          onToggleChatHistory()
        }}
      >
        <HugeiconsIcon
          icon={TransactionHistoryIcon}
          size={15}
          strokeWidth={1.6}
          className="shrink-0 text-zinc-600"
          aria-hidden
        />
        Chat history
      </button>
      <button
        type="button"
        className="rounded-md px-2 py-1.5 text-left text-[13px] text-zinc-800 hover:bg-zinc-100"
        onClick={() => {
          void handleLogout()
        }}
      >
        Log out
      </button>
    </div>
  )

  const avatarFrameClass =
    'relative flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-full'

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

  if (collapsed) {
    return (
      <div className="flex w-full shrink-0 flex-col px-4 pt-3 pb-1">
        <div className="relative h-9">
          <Popover open={accountMenuOpen} onOpenChange={setAccountMenuOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cn(
                  avatarFrameClass,
                  'absolute -top-[0.5px] -left-0.5 size-9 outline-none focus-visible:ring-2 focus-visible:ring-zinc-400'
                )}
                aria-label="Account menu"
              >
                {avatarBody}
              </button>
            </PopoverTrigger>
            <PopoverContent className="w-44 p-0" align="center" side="top" sideOffset={10}>
              {accountMenuBody}
            </PopoverContent>
          </Popover>
        </div>
      </div>
    )
  }

  return (
    <div className="flex shrink-0 items-center gap-2 px-4 pt-3 pb-1 -ml-0.5">
      <Link
        to="/profile"
        title="Profile"
        aria-label={`Profile (${primary})`}
        className={cn(avatarFrameClass, 'outline-none ring-offset-[#F7F7F7] focus-visible:ring-2 focus-visible:ring-zinc-400')}
        onClick={onNavigate}
      >
        {avatarBody}
      </Link>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] font-semibold tracking-[-0.02em] text-zinc-900">{primary}</p>
        {subtitle ? (
          <p className="truncate text-xs tracking-[-0.01em] text-zinc-500">{subtitle}</p>
        ) : null}
      </div>
      <Popover open={accountMenuOpen} onOpenChange={setAccountMenuOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="shrink-0 text-zinc-500 hover:text-zinc-900"
            aria-label="Account menu"
          >
            <HugeiconsIcon icon={MoreHorizontalIcon} size={16} strokeWidth={1.6} />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-44 p-0" align="end" side="top" sideOffset={8}>
          {accountMenuBody}
        </PopoverContent>
      </Popover>
    </div>
  )
}

function NavIcon({ icon, className }: { icon: SidebarIcon; className?: string }) {
  return (
    <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
      <HugeiconsIcon icon={icon} size={15} strokeWidth={1.6} className={className} />
    </span>
  )
}

function SidebarNavSections({
  pathname,
  onNavigate,
  sections,
  collapsed = false,
}: {
  pathname: string
  onNavigate: () => void
  sections: SidebarSection[]
  collapsed?: boolean
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-4 py-4">
      {sections.map((section, sectionIndex) => (
        <div
          key={section.title ?? `sidebar-block-${sectionIndex}-${section.items[0]?.href}`}
          className="w-full"
        >
          {section.title ? (
            <div
              className={cn(
                'mb-5 flex h-[13px] items-center px-2',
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
          <ul className="flex flex-col gap-0.5">
            {section.items.map((item) => {
              const itemPath = item.href.split('?')[0]
              const isActive = item.activeChatRoot
                ? pathname === '/chat'
                : pathname === itemPath || pathname.startsWith(`${itemPath}/`)
              return (
                <li key={item.href} className="relative h-9">
                  <Link
                    to={item.href}
                    title={collapsed ? item.text : undefined}
                    aria-label={collapsed ? item.text : undefined}
                    className={cn(
                      'flex min-h-9 select-none items-center gap-2.5 rounded-md py-1.5 text-[13px] font-normal transition-colors duration-150',
                      !collapsed && '-ml-0.5 pr-2 pl-2.5',
                      collapsed &&
                        'absolute -left-0.5 size-9 justify-center gap-0 px-0 py-0',
                      isActive
                        ? 'bg-zinc-200/50 text-zinc-900'
                        : 'text-zinc-600 hover:bg-zinc-200/30 hover:text-zinc-900',
                      item.comingSoon && 'cursor-not-allowed opacity-40 hover:bg-transparent'
                    )}
                    onClick={(e) => {
                      if (item.comingSoon) e.preventDefault()
                      else onNavigate()
                    }}
                  >
                    <NavIcon
                      icon={item.icon}
                      className={cn(
                        isActive ? 'text-zinc-900' : 'text-zinc-600',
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

function getFormattedDate() {
  const date = new Date()
  return date.toLocaleDateString('en-US', {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })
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
    <header
      className={cn(
        'relative flex h-10 w-full min-w-0 select-none items-center justify-between rounded-[10px] border border-zinc-200/50 bg-white/80 pl-4 pr-4 backdrop-blur-md'
      )}
    >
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

export function AppLayout({ marketData, marketLoading = false }: AppLayoutProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [chatHistoryOpen, setChatHistoryOpen] = useState(false)
  const [chatHistorySearchQuery, setChatHistorySearchQuery] = useState('')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [chatSessionApi, setChatSessionApi] = useState<ChatSessionPanelApi | null>(null)
  const location = useLocation()
  const navigate = useNavigate()
  const [currentDate, setCurrentDate] = useState('')
  const env = useEnvironmentContext()
  const { allTickerItems, safeIndex } = useHeaderMarketTicker(marketData)
  const { status: adminStatus, me: adminMe } = useAdminAuth()
  // Show the Memory entry whenever curated memory isn't *known* to be off.
  // - loading / unauthed / expired -> show it; clicking lands on /memory and
  //   RequireAdmin renders the inline login card. Without this, there is no
  //   discoverable entry point for an operator who hasn't logged in yet.
  // - authed -> respect the `curated_enabled` feature flag from /admin/auth/me.
  const showMemoryEntry = adminStatus === 'authed' ? Boolean(adminMe?.curated_enabled) : true
  const sidebarSections = useMemo(
    () => buildSidebarSections({ showMemory: showMemoryEntry }),
    [showMemoryEntry]
  )

  useEffect(() => {
    setCurrentDate(getFormattedDate())
  }, [])

  const toggleMobileMenu = useCallback(() => {
    setMobileMenuOpen((prev) => !prev)
  }, [])

  const closeMobileMenu = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  // Close sheet on navigation (Biome’s deps rule misfires here: we intentionally key off pathname).
  // biome-ignore lint/correctness/useExhaustiveDependencies: sync drawer with route changes
  useEffect(() => {
    setMobileMenuOpen(false)
  }, [location.pathname])

  // biome-ignore lint/correctness/useExhaustiveDependencies: chat rail only on /chat routes
  useEffect(() => {
    if (!location.pathname.startsWith('/chat')) {
      setChatHistoryOpen(false)
    }
  }, [location.pathname])

  const layoutOutletContext = useMemo<AppLayoutChatOutletContext>(
    () => ({
      chatHistoryOpen,
      setChatHistoryOpen,
      setChatSessionApi,
    }),
    [chatHistoryOpen, setChatHistoryOpen, setChatSessionApi]
  )

  const toggleChatHistory = useCallback(() => {
    setChatHistoryOpen((prev) => {
      if (!prev) {
        if (!location.pathname.startsWith('/chat')) {
          void navigate('/chat')
        }
        return true
      }
      return false
    })
  }, [location.pathname, navigate])

  const toggleSidebarCollapsed = useCallback(() => {
    setSidebarCollapsed((prev) => !prev)
  }, [])

  return (
    <div className="flex h-screen w-full overflow-hidden bg-[#F7F7F7] text-zinc-900 font-sans">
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
        {/* Chat — session history rail (left of app sidebar) */}
        <div
          className={cn(
            'flex h-full min-h-0 shrink-0 flex-col overflow-hidden transition-[width] duration-[360ms] ease-[cubic-bezier(0.4,0,0.2,1)]',
            chatHistoryOpen ? 'w-[380px]' : 'w-0'
          )}
        >
          <div
            className={cn(
              'flex h-full w-[380px] min-h-0 flex-col pl-[30px] pb-2 transition-opacity duration-250 ease-[cubic-bezier(0.2,0,0,1)]',
              chatHistoryOpen
                ? 'opacity-100 delay-75'
                : 'pointer-events-none opacity-0 delay-0'
            )}
          >
            {/* Rail TopBar (aligned with AppLayoutTopBar) */}
            <div className="relative z-40 shrink-0 overflow-visible pt-2.5 pb-0">
              <div className="mb-3.5 h-10">
                <div className="relative h-10">
                  <HugeiconsIcon
                    icon={Search01Icon}
                    size={16}
                    strokeWidth={1.6}
                    className="pointer-events-none absolute top-1/2 left-3 z-10 -translate-y-1/2 text-zinc-500"
                    aria-hidden
                  />
                  <Input
                    type="search"
                    placeholder="Search sessions"
                    value={chatHistorySearchQuery}
                    onChange={(e) => setChatHistorySearchQuery(e.target.value)}
                    className="relative h-10 rounded-[10px] border-zinc-200/50 bg-white/80 pl-9 text-[13px] font-normal tracking-[-0.01em] shadow-none backdrop-blur-md focus-visible:border-zinc-300/70 focus-visible:ring-0 focus-visible:ring-offset-0 [&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
                    aria-label="Search sessions"
                  />
                </div>
              </div>
            </div>

            {/* Rail Main Content (aligned with ChatPage) */}
            <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
              <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden rounded-[10px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_8px_24px_rgba(0,0,0,0.04)]">
                {chatSessionApi ? (
                  <ChatSessionSidebar
                    currentSessionId={chatSessionApi.sessionId}
                    refreshTrigger={chatSessionApi.sessionRefreshTrigger}
                    searchQuery={chatHistorySearchQuery}
                    onNewSession={chatSessionApi.onNewSession}
                    onSessionDeleted={chatSessionApi.onSessionDeleted}
                    onSessionSelect={async (id) => {
                      await chatSessionApi.onSessionSelect(id)
                      setChatHistoryOpen(false)
                    }}
                  />
                ) : (
                  <div className="flex h-full flex-col gap-3 p-3">
                    <Card>
                      <CardHeader className="p-4 pb-2">
                        <CardTitle className="text-sm font-medium">Chat</CardTitle>
                        <CardDescription className="text-xs">
                          Open chat to list and switch sessions.
                        </CardDescription>
                      </CardHeader>
                      <CardContent className="flex flex-col gap-2 p-4 pt-0">
                        <Button
                          type="button"
                          className="w-full"
                          variant="outline"
                          size="sm"
                          asChild
                        >
                          <Link to="/chat?new=1">Ask Vestry</Link>
                        </Button>
                      </CardContent>
                    </Card>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        <aside
          data-app-sidebar
          className={cn(
            // z-50: mobile drawer above scrim; md:z-0: flex sibling must not stack above main (static flex items still use z-index)
            'fixed inset-y-0 left-0 z-50 flex w-[248px] flex-col overflow-hidden bg-[#F7F7F7] pt-14 transition-[width,transform] duration-300 ease-in-out md:static md:z-0 md:translate-x-0 md:relative',
            sidebarCollapsed ? 'md:w-[65px]' : 'md:w-[248px]',
            mobileMenuOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
          )}
        >
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!sidebarCollapsed}
            onClick={toggleSidebarCollapsed}
            className="absolute top-2.5 left-3 z-[110] hidden size-10 rounded-[10px] bg-transparent text-zinc-500 hover:bg-transparent hover:text-zinc-900 aria-expanded:bg-transparent aria-expanded:text-zinc-500 dark:hover:bg-transparent md:inline-flex"
          >
            <HugeiconsIcon
              icon={sidebarCollapsed ? LayoutAlignLeftIcon : LayoutAlignRightIcon}
              size={16}
              strokeWidth={1.6}
            />
          </Button>
          <div className="flex h-full min-h-0 w-full min-w-0 flex-col pb-2">
            <SidebarNavSections
              pathname={location.pathname}
              onNavigate={closeMobileMenu}
              sections={sidebarSections}
              collapsed={sidebarCollapsed}
            />
            <SidebarProfileFooter
              collapsed={sidebarCollapsed}
              onNavigate={closeMobileMenu}
              onToggleChatHistory={toggleChatHistory}
              chatHistoryOpen={chatHistoryOpen}
            />
          </div>
        </aside>

        {/* ==========================================
          MAIN CONTENT AREA (Outlet)
          ========================================== */}
        <div className="relative z-0 flex min-h-0 min-w-0 flex-1 flex-col bg-[#F7F7F7] pr-[30px] pb-2 md:z-10">
          {/* TopBar: high z on desktop so flex sidebar never paints over the date strip; mobile stays below drawer (z-50) */}
          <div className="relative z-40 shrink-0 overflow-visible pt-2.5 pb-0 md:z-[100]">
            <div className="mb-3.5 flex w-full min-w-0 flex-row items-center">
              <div className="flex min-w-0 w-full max-w-[479px] shrink-0 items-center">
                <AppLayoutTopBar
                  currentDate={currentDate}
                  env={env}
                  marketLoading={marketLoading}
                  allTickerItems={allTickerItems}
                  safeIndex={safeIndex}
                  onOpenMobileMenu={toggleMobileMenu}
                />
              </div>
              <AppLayoutSpendToolbar className="ml-auto hidden w-auto min-w-0 shrink-0 md:flex" />
            </div>
          </div>

          <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
            <main className="relative flex min-h-0 flex-1 flex-col overflow-hidden rounded-[10px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.03),0_8px_24px_rgba(0,0,0,0.04)]">
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                <Outlet context={layoutOutletContext} />
              </div>
            </main>
          </div>
        </div>
      </div>
    </div>
  )
}
