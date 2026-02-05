import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { cn } from '@/lib/utils'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import './GlobalNav.css'

type MenuItem = {
  text: string
  href: string
  comingSoon?: boolean
}

type MenuGroup = {
  title: string
  items: MenuItem[]
}

type SubmenuData = {
  groups: MenuGroup[]
}

interface GlobalNavProps {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}

const SUBMENU_DATA: Record<string, SubmenuData> = {
  analysis: {
    groups: [
      {
        title: 'Quantitative Engine',
        items: [
          { text: 'Overview', href: '/quant' },
          { text: 'Portfolio Analysis', href: '/quant/portfolio', comingSoon: true },
          { text: 'Risk Metrics', href: '/quant/risk', comingSoon: true },
          { text: 'Backtesting', href: '/quant/backtest', comingSoon: true },
        ]
      },
      {
        title: 'Intelligence',
        items: [
          { text: 'AI Research', href: '/chat' },
          { text: 'Deep Scan', href: '/chat/scan', comingSoon: true },
          { text: 'Agent Reports', href: '/chat/reports', comingSoon: true },
          { text: 'Changelog', href: '/changelog' },
        ]
      }
    ]
  },
  ledger: {
    groups: [
      {
        title: 'Daily Bookkeeping',
        items: [
          { text: 'Transactions', href: '/transactions' },
          { text: 'Quick Add', href: '/transactions/new', comingSoon: true },
          { text: 'Recurring', href: '/transactions/recurring', comingSoon: true },
        ]
      },
      {
        title: 'Financial Health',
        items: [
          { text: 'Cash Flow', href: '/analytics/cashflow', comingSoon: true },
          { text: 'Net Worth', href: '/analytics/networth', comingSoon: true },
          { text: 'Budgeting', href: '/analytics/budget', comingSoon: true },
          { text: 'Savings', href: '/savings' },
        ]
      }
    ]
  }
}

function SubmenuContent({ menuType, onClose }: { menuType: string; onClose: () => void }) {
  const data = SUBMENU_DATA[menuType]
  if (!data) return null

  return (
    <div className="globalnav-submenu-content">
      {data.groups.map((group, groupIndex) => (
        <div
          key={groupIndex}
          className={cn(
            "globalnav-submenu-group",
            groupIndex === 0 && "globalnav-submenu-group-elevated"
          )}
        >
          <h2 className="globalnav-submenu-header">{group.title}</h2>
          <ul className="globalnav-submenu-list">
            {group.items.map((item, itemIndex) => (
              <li key={itemIndex} className="globalnav-submenu-list-item">
                <Link
                  to={item.href}
                  className={cn(
                    "globalnav-submenu-link",
                    item.comingSoon && "globalnav-submenu-link--coming-soon"
                  )}
                  onClick={(e) => {
                    if (item.comingSoon) e.preventDefault()
                    else onClose()
                  }}
                >
                  {item.text}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

function MobileMenu({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) {
  return (
    <>
      <div
        className={cn("globalnav-mobile-overlay", isOpen && "show")}
        onClick={onClose}
      />
      <div className={cn("globalnav-mobile-menu", isOpen && "show")}>
        {Object.entries(SUBMENU_DATA).map(([key, data]) => (
          <div key={key} className="globalnav-mobile-section">
            <h3 className="globalnav-mobile-section-title text-[11px] font-medium text-brown-900/60 mb-4 px-6">
              {key}
            </h3>
            {data.groups.map((group, gIdx) => (
              <div key={gIdx} className="globalnav-submenu-group">
                <h3 className="globalnav-submenu-header">{group.title}</h3>
                <ul className="globalnav-submenu-list">
                  {group.items.map((item, iIdx) => (
                    <li key={iIdx} className="globalnav-submenu-list-item">
                      <Link 
                        to={item.href} 
                        className={cn(
                          "globalnav-submenu-link",
                          item.comingSoon && "globalnav-submenu-link--coming-soon"
                        )}
                        onClick={(e) => {
                          if (item.comingSoon) e.preventDefault()
                          else onClose()
                        }}
                      >
                        {item.text}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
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
    day: 'numeric'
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
  const [activeMenu, setActiveMenu] = useState<string | null>(null)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [tickerIndex, setTickerIndex] = useState(0)
  const hideTimeoutRef = useRef<number | null>(null)
  const lastActiveMenuRef = useRef<string>('analysis')
  const location = useLocation()
  const [currentDate, setCurrentDate] = useState('')

  // Memoize ticker items to prevent recreation on every render
  const allTickerItems = useMemo(() => {
    if (!marketData) return []
    return [
      ...marketData.indices.map(m => ({ label: m.label, change: m.change_percent, trend: m.trend })),
      ...marketData.crypto.map(m => ({ label: m.label, change: m.change_percent, trend: m.trend })),
      ...marketData.fx_rates.map(m => ({ label: m.label, change: m.change_percent, trend: m.trend })),
    ]
  }, [marketData])

  // Stable ticker rotation using ref for count
  const tickerCountRef = useRef(allTickerItems.length)
  tickerCountRef.current = allTickerItems.length

  // Reset index if out of bounds
  const safeIndex = allTickerItems.length > 0 
    ? tickerIndex % allTickerItems.length 
    : 0

  useEffect(() => {
    const interval = setInterval(() => {
      setTickerIndex(prev => {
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

  // Track last active menu for fade-out animation
  useEffect(() => {
    if (activeMenu) {
      lastActiveMenuRef.current = activeMenu
    }
  }, [activeMenu])

  const clearHideTimeout = useCallback(() => {
    if (hideTimeoutRef.current !== null) {
      window.clearTimeout(hideTimeoutRef.current)
      hideTimeoutRef.current = null
    }
  }, [])

  const showSubmenu = useCallback((menuType: string) => {
    clearHideTimeout()
    setActiveMenu(menuType)
  }, [clearHideTimeout])

  const hideSubmenu = useCallback(() => {
    clearHideTimeout()
    hideTimeoutRef.current = window.setTimeout(() => {
      setActiveMenu(null)
    }, 120) // Small delay to prevent flicker on menu switch
  }, [clearHideTimeout])

  const handleMouseEnter = useCallback((menuType: string) => {
    if (window.innerWidth > 833) {
      showSubmenu(menuType)
    }
  }, [showSubmenu])

  const handleMouseLeave = useCallback(() => {
    if (window.innerWidth > 833) {
      hideSubmenu()
    }
  }, [hideSubmenu])

  const toggleMobileMenu = useCallback(() => {
    setMobileMenuOpen((prev) => !prev)
  }, [])

  const closeMobileMenu = useCallback(() => {
    setMobileMenuOpen(false)
  }, [])

  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth > 833) {
        setMobileMenuOpen(false)
      }
      setActiveMenu(null)
    }
    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as HTMLElement
      if (!target.closest('.globalnav')) {
        setActiveMenu(null)
      }
    }
    document.addEventListener('click', handleClickOutside)
    return () => document.removeEventListener('click', handleClickOutside)
  }, [])

  useEffect(() => {
    if (mobileMenuOpen) {
      document.body.style.overflow = 'hidden'
    } else {
      document.body.style.overflow = ''
    }
    return () => { document.body.style.overflow = '' }
  }, [mobileMenuOpen])

  // Close mobile menu on route change
  useEffect(() => {
    setMobileMenuOpen(false)
    setActiveMenu(null)
  }, [location])

  return (
    <nav className={cn("globalnav", activeMenu && "is-dropdown-open", mobileMenuOpen && "is-mobile-open")}>
      <div className="globalnav-content">
        
        {/* ROW 1: Header (Date, Logo, Market) */}
        <div className="globalnav-header-row">
          {/* Mobile Menu Trigger (Left on Mobile) */}
          <div className="globalnav-menutrigger">
            <button
              className="globalnav-menutrigger-button"
              aria-label="Menu"
              onClick={toggleMobileMenu}
            >
              <svg width="18" height="18" viewBox="0 0 18 18">
                <polyline
                  className={cn(
                    "globalnav-menutrigger-bread globalnav-menutrigger-bread-top transition-all duration-300",
                    mobileMenuOpen && "rotate-45 translate-y-[5px]"
                  )}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  points="2 5, 16 5"
                />
                <polyline
                  className={cn(
                    "globalnav-menutrigger-bread globalnav-menutrigger-bread-bottom transition-all duration-300",
                    mobileMenuOpen && "-rotate-45 -translate-y-[5px]"
                  )}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  points="2 12, 16 12"
                />
              </svg>
            </button>
          </div>

          <div className="globalnav-date-section">
            <span className="globalnav-date-today">{currentDate}</span>
            <span className="globalnav-paper-link">Today's Paper</span>
          </div>

          <div className="globalnav-brand-container">
            <Link to="/" className="globalnav-brand">
              Vestry.
            </Link>
          </div>

          {/* Market Section - Rotating ticker like NYT */}
          <div className="globalnav-market-section">
            {marketLoading ? (
              <span className="globalnav-market-loading">Loading...</span>
            ) : allTickerItems.length > 0 ? (
              <div className="globalnav-market-item">
                <span className="globalnav-market-label">
                  {allTickerItems[safeIndex].label}
                </span>
                <span 
                  className={cn(
                    "globalnav-market-change",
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

        {/* ROW 2: Navigation Links */}
        <div className="globalnav-nav-row">
          <ul className="globalnav-list">
            <li
              className={cn("globalnav-item", activeMenu === 'analysis' && "is-active")}
              onMouseEnter={() => handleMouseEnter('analysis')}
              onMouseLeave={handleMouseLeave}
            >
              <Link to="/quant" className="globalnav-link">
                <span className="globalnav-link-text">Intelligence</span>
              </Link>
            </li>
            <li
              className={cn("globalnav-item", activeMenu === 'ledger' && "is-active")}
              onMouseEnter={() => handleMouseEnter('ledger')}
              onMouseLeave={handleMouseLeave}
            >
              <Link to="/transactions" className="globalnav-link">
                <span className="globalnav-link-text">Ledger</span>
              </Link>
            </li>
          </ul>
        </div>

      </div>

      {/* Desktop dropdown host - uses CSS max-height for animation */}
      <div
        className={cn("globalnav-dropdown-host", activeMenu && "show")}
        onMouseEnter={clearHideTimeout}
        onMouseLeave={handleMouseLeave}
      >
        <SubmenuContent
          menuType={activeMenu || lastActiveMenuRef.current}
          onClose={() => setActiveMenu(null)}
        />
      </div>

      <MobileMenu isOpen={mobileMenuOpen} onClose={closeMobileMenu} />
    </nav>
  )
}
