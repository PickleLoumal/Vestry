import { VestryLogo } from '@/components/brand/VestryLogo'
import { cn } from '@/lib/utils'
import { WeatherIcon } from '@/pages/ChatPage/ContextBar'
import { useEnvironmentContext } from '@/pages/ChatPage/useEnvironmentContext'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import { Pencil2Icon } from '@radix-ui/react-icons'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import './GlobalNav.css'

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
  /** Show pencil icon (Ask Vestry entry) */
  pencil?: boolean
}

type SidebarSection = {
  title?: string
  items: MenuItem[]
}

interface GlobalNavProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

/** Mirrors AppLayout `SIDEBAR_SECTIONS` */
const SIDEBAR_SECTIONS: SidebarSection[] = [
  {
    items: [
      { text: 'Ask Vestry', href: '/chat?new=1', pencil: true },
      { text: 'Agent Reports', href: '/chat/reports', comingSoon: true },
    ],
  },
  {
    title: 'Core Ledger',
    items: [
      { text: 'Overview', href: '/quant' },
      { text: 'Transactions', href: '/transactions' },
      { text: 'Accounts', href: '/accounts' },
      { text: 'Goals', href: '/goals' },
      { text: 'Subscriptions', href: '/subscriptions' },
      { text: 'Installments', href: '/installments' },
    ],
  },
  {
    title: 'Configuration',
    items: [
      { text: 'Categories', href: '/categories' },
      { text: 'Budgeting', href: '/budgeting' },
      { text: 'Savings', href: '/savings' },
    ],
  },
  {
    title: 'Quant & Research',
    items: [
      { text: 'Portfolio Analysis', href: '/quant/portfolio', comingSoon: true },
      { text: 'Risk Metrics', href: '/quant/risk', comingSoon: true },
    ],
  },
]

function SidebarMenu({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) {
  return (
    <>
      <div
        className={cn('globalnav-mobile-overlay', isOpen && 'show')}
        onClick={onClose}
        onKeyDown={(event) => {
          if (event.key === 'Escape') onClose()
        }}
      />
      <div className={cn('globalnav-sidebar flex flex-col gap-6', isOpen && 'show')}>
        {SIDEBAR_SECTIONS.map((section, sectionIndex) => (
          <div
            key={section.title ?? `sidebar-block-${sectionIndex}-${section.items[0]?.href}`}
            className="globalnav-sidebar-section"
          >
            {section.title ? (
              <h3 className="globalnav-sidebar-section-title mb-2">{section.title}</h3>
            ) : null}
            <ul className="space-y-1">
              {section.items.map((item, iIdx) => (
                <li key={`${section.title}-${iIdx}`}>
                  <Link
                    to={item.href}
                    className={cn(
                      'globalnav-submenu-link inline-flex items-center gap-2',
                      item.comingSoon && 'opacity-40 cursor-not-allowed'
                    )}
                    onClick={(e) => {
                      if (item.comingSoon) e.preventDefault()
                      else onClose()
                    }}
                  >
                    {item.pencil ? (
                      <Pencil2Icon className="size-[18px] shrink-0" aria-hidden />
                    ) : null}
                    {item.text}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </>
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

// Market display helper
const formatChange = (change: number | null) => {
  if (change === null) return '—'
  const sign = change >= 0 ? '+' : ''
  return `${sign}${change.toFixed(2)}%`
}

// Ticker rotation interval (milliseconds)
const TICKER_ROTATE_INTERVAL = 5000 // 5 seconds

export function GlobalNav({ marketData, marketLoading = false }: GlobalNavProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [tickerIndex, setTickerIndex] = useState(0)
  const location = useLocation()
  const [currentDate, setCurrentDate] = useState('')
  const env = useEnvironmentContext()

  // Memoize ticker items to prevent recreation on every render
  const allTickerItems = useMemo(() => {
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

  // Stable ticker rotation using ref for count
  const tickerCountRef = useRef(allTickerItems.length)
  tickerCountRef.current = allTickerItems.length

  // Reset index if out of bounds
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

  useEffect(() => {
    setCurrentDate(getFormattedDate())
  }, [])

  const toggleMobileMenu = useCallback(() => {
    setMobileMenuOpen((prev) => !prev)
  }, [])

  const closeMobileMenu = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  useEffect(() => {
    const handleResize = () => {
      // We no longer close on resize > 833 since this is the primary nav now
      // But we might want to keep it if we had a desktop mode.
      // Since we switched to sidebar only, we don't need to close it on resize unless we want to.
      // Keeping it open is fine, or closing it is fine. Let's leave it.
    }
    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  useEffect(() => {
    if (mobileMenuOpen) {
      document.body.style.overflow = 'hidden'
    } else {
      document.body.style.overflow = ''
    }
    return () => {
      document.body.style.overflow = ''
    }
  }, [mobileMenuOpen])

  // Close mobile menu on route change
  useEffect(() => {
    setMobileMenuOpen(false)
  }, [location])

  return (
    <nav className={cn('globalnav', mobileMenuOpen && 'is-mobile-open')}>
      <div className="globalnav-content">
        {/* ROW 1: Header (Date, Logo, Market) */}
        <div className="globalnav-header-row">
          {/* Menu Trigger (Always visible) */}
          <div className="flex items-center flex-1">
            <div className="globalnav-menutrigger">
              <button
                type="button"
                className="globalnav-menutrigger-button"
                aria-label="Menu"
                onClick={toggleMobileMenu}
              >
                <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
                  {/* Top line */}
                  <polyline
                    className={cn(
                      'origin-center transition-[opacity,transform] duration-300',
                      mobileMenuOpen ? 'rotate-45 translate-y-[0px]' : 'translate-y-[-4px]'
                    )}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    points="2 9, 16 9"
                  />
                  {/* Middle line - fades out when open */}
                  <polyline
                    className={cn(
                      'transition-opacity duration-300',
                      mobileMenuOpen ? 'opacity-0' : 'opacity-100'
                    )}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    points="2 9, 16 9"
                  />
                  {/* Bottom line */}
                  <polyline
                    className={cn(
                      'origin-center transition-[opacity,transform] duration-300',
                      mobileMenuOpen ? '-rotate-45 translate-y-[0px]' : 'translate-y-[4px]'
                    )}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    points="2 9, 16 9"
                  />
                </svg>
              </button>
            </div>

            <div className="globalnav-date-section hidden md:flex">
              <span className="globalnav-date-today">{currentDate}</span>
              {(env.city || env.temperature != null) && (
                <span className="globalnav-paper-link flex items-center gap-1.5">
                  {env.city}
                  {env.temperature != null && env.weatherCode && (
                    <>
                      {env.city && <span className="opacity-40">·</span>}
                      <span className="inline-flex items-center gap-1">
                        <WeatherIcon code={env.weatherCode} />
                        <span className="tabular-nums leading-none">{env.temperature}°</span>
                      </span>
                    </>
                  )}
                </span>
              )}
            </div>
          </div>

          <div className="globalnav-brand-container">
            <Link to="/" className="globalnav-brand" aria-label="Vestry home">
              <VestryLogo className="globalnav-brand-logo" />
            </Link>
          </div>

          {/* Market Section - Rotating ticker like NYT */}
          <div className="globalnav-market-section">
            {marketLoading ? (
              <span className="globalnav-market-loading">Loading...</span>
            ) : allTickerItems.length > 0 ? (
              <div className="globalnav-market-item">
                <span className="globalnav-market-label">{allTickerItems[safeIndex].label}</span>
                <span
                  className={cn(
                    'globalnav-market-change',
                    allTickerItems[safeIndex].trend === 'up' ? 'is-up' : 'is-down'
                  )}
                >
                  {formatChange(allTickerItems[safeIndex].change ?? null)}
                  {allTickerItems[safeIndex].trend === 'up' ? ' ↑' : ' ↓'}
                </span>
              </div>
            ) : null}
          </div>
        </div>
      </div>

      <SidebarMenu isOpen={mobileMenuOpen} onClose={closeMobileMenu} />
    </nav>
  )
}
