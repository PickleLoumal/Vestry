import { SidebarLedgerQuickEntry } from '@/components/layout/SidebarLedgerQuickEntry'
import { cn } from '@/lib/utils'
import { WeatherIcon } from '@/pages/ChatPage/ContextBar'
import { useEnvironmentContext } from '@/pages/ChatPage/useEnvironmentContext'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import {
  ActivityLogIcon,
  ArchiveIcon,
  BarChartIcon,
  CalendarIcon,
  CardStackIcon,
  CounterClockwiseClockIcon,
  DashboardIcon,
  HamburgerMenuIcon,
  LayersIcon,
  ListBulletIcon,
  LoopIcon,
  MagicWandIcon,
  MagnifyingGlassIcon,
  PieChartIcon,
  PlusCircledIcon,
  ReaderIcon,
  TargetIcon,
  TokensIcon,
  UpdateIcon,
  ViewGridIcon,
} from '@radix-ui/react-icons'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import '@/components/ui/GlobalNav.css'

type RadixIcon = any

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
  /** Semantic pick for finance / quant workflows ([Radix Icons](https://www.radix-ui.com/icons), 15×15 base grid) */
  icon: RadixIcon
}

type MenuGroup = {
  title?: string
  items: MenuItem[]
}

type SubmenuData = {
  groups: MenuGroup[]
}

interface AppLayoutProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

const SUBMENU_DATA: Record<string, SubmenuData> = {
  analysis: {
    groups: [
      {
        title: 'Quantitative Engine',
        items: [
          { text: 'Overview', href: '/quant', icon: DashboardIcon }, // market / performance time series
          {
            text: 'Portfolio Analysis',
            href: '/quant/portfolio',
            comingSoon: true,
            icon: PieChartIcon,
          }, // weights / allocation
          { text: 'Risk Metrics', href: '/quant/risk', comingSoon: true, icon: ActivityLogIcon }, // exposures / factor stack / volatility
          {
            text: 'Backtesting',
            href: '/quant/backtest',
            comingSoon: true,
            icon: CounterClockwiseClockIcon,
          }, // historical replay
        ],
      },
      {
        title: 'Intelligence',
        items: [
          { text: 'AI Research', href: '/chat', icon: MagicWandIcon },
          { text: 'Deep Scan', href: '/chat/scan', comingSoon: true, icon: MagnifyingGlassIcon },
          { text: 'Agent Reports', href: '/chat/reports', comingSoon: true, icon: ReaderIcon },
          { text: 'Changelog', href: '/changelog', icon: UpdateIcon },
        ],
      },
    ],
  },
  ledger: {
    groups: [
      {
        title: 'Daily Bookkeeping',
        items: [
          { text: 'Transactions', href: '/transactions', icon: ListBulletIcon }, // GL / register grid
          { text: 'Accounts', href: '/accounts', icon: TokensIcon },
          { text: 'Categories', href: '/categories', icon: LayersIcon },
          { text: 'Quick Add', href: '/transactions/new', comingSoon: true, icon: PlusCircledIcon },
          { text: 'Recurring', href: '/transactions/recurring', comingSoon: true, icon: LoopIcon }, // accrual / periodicity
          { text: 'Installments', href: '/installments', icon: CardStackIcon }, // amortization schedule
          { text: 'Subscriptions', href: '/subscriptions', icon: CalendarIcon }, // renewals / billing cadence
        ],
      },
    ],
  },
  'financial health': {
    groups: [
      {
        items: [
          { text: 'Cash Flow', href: '/analytics/cashflow', comingSoon: true, icon: BarChartIcon }, // cash-flow statement lines
          { text: 'Net Worth', href: '/analytics/networth', comingSoon: true, icon: TargetIcon }, // balance-sheet headline
          { text: 'Budgeting', href: '/analytics/budget', comingSoon: true, icon: ViewGridIcon }, // envelopes / budget grid
          { text: 'Savings', href: '/savings', icon: ArchiveIcon }, // earmarked / set-aside pools
        ],
      },
    ],
  },
}

function NavIcon({ icon: Icon, className }: { icon: RadixIcon; className?: string }) {
  return (
    <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden>
      <Icon className={cn('size-[14px] opacity-80', className)} />
    </span>
  )
}

function SidebarNavSections({
  pathname,
  onNavigate,
}: {
  pathname: string
  onNavigate: () => void
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-8 overflow-y-auto px-4 py-4">
      {Object.entries(SUBMENU_DATA).map(([sectionKey, data]) => (
        <div key={sectionKey}>
          <h3 className="globalnav-sidebar-section-title mb-3 px-2">{sectionKey}</h3>
          <div className="flex flex-col gap-4">
            {data.groups.map((group) => (
              <div key={`${sectionKey}-${group.title ?? 'main'}`}>
                {group.title && (
                  <h4 className="mb-1 px-2 text-[10px] font-medium text-zinc-400">{group.title}</h4>
                )}
                <ul className="flex flex-col gap-0.5">
                  {group.items.map((item) => {
                    const isActive = pathname === item.href || pathname.startsWith(`${item.href}/`)
                    return (
                      <li key={item.href}>
                        <Link
                          to={item.href}
                          className={cn(
                            'flex min-h-9 select-none items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] font-medium transition-colors',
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
                              isActive ? 'text-zinc-800' : 'text-zinc-400',
                              item.comingSoon && 'text-zinc-300'
                            )}
                          />
                          <span className="min-w-0 flex-1 truncate">{item.text}</span>
                          {item.comingSoon && (
                            <span className="ml-auto rounded border border-zinc-200 px-1 py-0.5 font-mono text-[9px] text-zinc-400">
                              SOON
                            </span>
                          )}
                        </Link>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ))}
          </div>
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

const formatChange = (change: number | null) => {
  if (change === null) return '—'
  const sign = change >= 0 ? '+' : ''
  return `${sign}${change.toFixed(2)}%`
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
        'relative flex h-8 select-none items-center justify-between rounded-[10px] border border-zinc-200/50 bg-white/80 px-4 backdrop-blur-md'
      )}
    >
      <div className="flex items-center gap-4">
        {/* Mobile toggle */}
        <button
          type="button"
          className="p-1 text-zinc-600 transition-colors hover:text-zinc-900 md:hidden"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
        >
          <HamburgerMenuIcon className="size-[14px]" aria-hidden />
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
                    <span className="tabular-nums">{env.temperature}°</span>
                  </span>
                </>
              )}
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center">
        {marketLoading ? (
          <span className="text-[11px] text-zinc-400">Loading market data...</span>
        ) : row ? (
          <div className="flex items-baseline gap-1.5 text-[11px]">
            <span className="text-zinc-600">{row.label}</span>
            <span
              className={cn(
                'font-medium tabular-nums',
                row.trend === 'up' ? 'text-emerald-600' : 'text-red-600'
              )}
            >
              {formatChange(row.change ?? null)}
              {row.trend === 'up' ? ' ↑' : ' ↓'}
            </span>
          </div>
        ) : null}
      </div>
    </header>
  )
}

export function AppLayout({ marketData, marketLoading = false }: AppLayoutProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const location = useLocation()
  const [currentDate, setCurrentDate] = useState('')
  const env = useEnvironmentContext()
  const { allTickerItems, safeIndex } = useHeaderMarketTicker(marketData)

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

  return (
    <div className="flex h-screen w-full overflow-hidden bg-[#F3F4F3] text-zinc-900 font-sans">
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

      <aside
        data-app-sidebar
        className={cn(
          // z-50: mobile drawer above scrim; md:z-0: flex sibling must not stack above main (static flex items still use z-index)
          'fixed inset-y-0 left-0 z-50 flex w-[248px] flex-col bg-[#F3F4F3] pt-14 transition-transform duration-300 ease-in-out md:static md:z-0 md:translate-x-0',
          mobileMenuOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'
        )}
      >
        {/* Sidebar header */}
        <div className="flex items-center px-6 pb-4">
          <Link
            to="/"
            className="select-none font-['UnifrakturMaguntia'] text-2xl tracking-tight text-zinc-900 transition-opacity hover:opacity-80"
          >
            Vestry.
          </Link>
        </div>

        <SidebarNavSections pathname={location.pathname} onNavigate={closeMobileMenu} />
        <SidebarLedgerQuickEntry />
      </aside>

      {/* ==========================================
          MAIN CONTENT AREA (Outlet)
          ========================================== */}
      <div className="relative z-0 flex min-w-0 flex-1 flex-col overflow-hidden bg-[#F3F4F3] pr-2 pb-2 md:z-10">
        {/* TopBar: high z on desktop so flex sidebar never paints over the date strip; mobile stays below drawer (z-50) */}
        <div className="relative z-40 shrink-0 select-none pt-2.5 pb-3.5 md:z-[100]">
          <AppLayoutTopBar
            currentDate={currentDate}
            env={env}
            marketLoading={marketLoading}
            allTickerItems={allTickerItems}
            safeIndex={safeIndex}
            onOpenMobileMenu={toggleMobileMenu}
          />
        </div>

        {/* Page Content Container (Card-like) */}
        <main className="relative flex-1 overflow-y-auto rounded-[10px] border border-zinc-200/50 bg-white">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
