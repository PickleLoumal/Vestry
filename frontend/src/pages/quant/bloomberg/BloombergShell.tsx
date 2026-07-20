import { cn } from '@/lib/utils'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import type { MarketDataResponse } from '@/shared/api/generated/model'
import {
  ChevronLeft,
  ChevronRight,
  Download,
  HelpCircle,
  Home,
  Printer,
  Search,
  Settings2,
  Star,
  XCircle,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'

type BloombergShellProps = {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
  children: ReactNode
}

type BloombergNavItem = {
  code: string
  label: string
  href: string
  keyLabel: string
}

const BLOOMBERG_NAV: BloombergNavItem[] = [
  { code: 'OVR', label: 'Overview', href: '/quant/bloomberg', keyLabel: 'F1' },
  { code: 'TXN', label: 'Transactions', href: '/transactions', keyLabel: 'F2' },
  { code: 'ACC', label: 'Accounts', href: '/accounts', keyLabel: 'F3' },
  { code: 'SUB', label: 'Subscriptions', href: '/subscriptions', keyLabel: 'F4' },
  { code: 'BDG', label: 'Budgeting', href: '/settings/budgeting', keyLabel: 'F5' },
  { code: 'CAT', label: 'Categories', href: '/settings/categories', keyLabel: 'F6' },
  { code: 'RISK', label: 'Risk Metrics', href: '/quant/risk', keyLabel: 'F7' },
  { code: 'OLD', label: 'Classic Overview', href: '/quant', keyLabel: 'F8' },
]

function BloombergTicker({
  marketData,
  marketLoading,
}: {
  marketData?: MarketDataResponse | null
  marketLoading?: boolean
}) {
  const rows =
    marketData == null
      ? []
      : [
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

  const tickerRows = rows.length > 0 ? rows : [{ label: 'VES/TERM', change: 0, trend: 'flat' }]

  return (
    <div className="min-w-0 flex-1 overflow-hidden">
      <div className="bb-mono flex h-full min-w-max items-center gap-5 px-4 text-[11px] uppercase tracking-[0.04em] [animation:bloombergTicker_42s_linear_infinite]">
        {[...tickerRows, ...tickerRows].map((item, index) => {
          const change =
            typeof item.change === 'number' && Number.isFinite(item.change) ? item.change : 0
          const positive = item.trend === 'up' || change > 0
          const negative = item.trend === 'down' || change < 0
          return (
            <span
              key={`${item.label}-${index}`}
              className="inline-flex shrink-0 items-center gap-2 text-[#8f8a7a]"
            >
              <span className="text-[#d8d4c7]">{item.label}</span>
              <span
                className={cn(
                  'tabular-nums',
                  positive && 'text-[#3aa76d]',
                  negative && 'text-[#c75346]',
                  !positive && !negative && 'text-[#8f8a7a]'
                )}
              >
                {marketLoading ? '...' : `${change >= 0 ? '+' : ''}${change.toFixed(2)}%`}
              </span>
            </span>
          )
        })}
      </div>
    </div>
  )
}

export function BloombergShell({ marketData, marketLoading, children }: BloombergShellProps) {
  const { currency: reportingCurrency } = useReportingCurrency()
  const location = useLocation()

  return (
    <div className="bb-terminal-root flex h-screen w-full flex-col overflow-hidden bg-[#11110f] text-[#d8d4c7]">
      <header className="shrink-0 border-b border-[#34342d] bg-[#171713]">
        <div className="grid min-h-10 grid-cols-[auto_1fr_auto] items-center border-b border-[#34342d] text-[11px] uppercase tracking-[0.12em]">
          <div className="flex h-full items-center border-r border-[#34342d]">
            <Link
              to="/quant/bloomberg"
              className="flex h-full items-center gap-2 bg-[#c28a2c] px-3 font-semibold text-[#11110f]"
            >
              <Home className="size-3.5" />
              VES
            </Link>
            <button
              type="button"
              className="flex h-full items-center border-r border-[#34342d] px-3 text-[#8f8a7a] hover:bg-[#22221d] hover:text-[#d0a35a]"
              aria-label="Back"
            >
              <ChevronLeft className="size-3.5" />
            </button>
            <button
              type="button"
              className="flex h-full items-center px-3 text-[#8f8a7a] hover:bg-[#22221d] hover:text-[#d0a35a]"
              aria-label="Forward"
            >
              <ChevronRight className="size-3.5" />
            </button>
          </div>

          <div className="min-w-0 px-3">
            <div className="flex min-w-0 items-center gap-2">
              <span className="shrink-0 text-[#c28a2c]">Loaded Security</span>
              <span className="truncate text-[#d8d4c7]">
                VES LEDGER {reportingCurrency ?? '—'} Private Capital Monitor
              </span>
              <span className="hidden shrink-0 text-[#777264] md:inline">
                Panel 1 / Function OVR
              </span>
            </div>
          </div>

          <div className="flex h-full items-center border-l border-[#34342d] text-[#8f8a7a]">
            {[
              { label: 'Fav', icon: Star },
              { label: 'Export', icon: Download },
              { label: 'Print', icon: Printer },
              { label: 'Help', icon: HelpCircle },
              { label: 'Settings', icon: Settings2 },
              { label: 'Cancel', icon: XCircle },
            ].map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.label}
                  type="button"
                  className="hidden h-full items-center gap-1 border-r border-[#34342d] px-3 hover:bg-[#22221d] hover:text-[#d0a35a] sm:flex"
                >
                  <Icon className="size-3.5" />
                  <span className="hidden xl:inline">{item.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div className="grid min-h-11 grid-cols-1 border-b border-[#34342d] lg:grid-cols-[minmax(22rem,42rem)_1fr]">
          <div className="flex min-w-0 items-center gap-2 border-b border-[#34342d] px-3 lg:border-b-0 lg:border-r">
            <span className="shrink-0 bg-[#174a6f] px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-white">
              Command
            </span>
            <div className="flex min-w-0 flex-1 items-center gap-2 bg-[#10283b] px-3 py-1.5 text-[12px] text-[#d8d4c7] ring-1 ring-[#245b82]">
              <Search className="size-3.5 shrink-0 text-[#8f8a7a]" />
              <span className="truncate">
                OVR &lt;GO&gt; / analyze net worth, cashflow and ledger tape
              </span>
            </div>
          </div>
          <BloombergTicker marketData={marketData} marketLoading={marketLoading} />
        </div>

        <nav className="flex min-h-10 items-stretch overflow-x-auto border-b border-[#34342d] bg-[#171713]">
          {BLOOMBERG_NAV.map((item) => {
            const itemPath = item.href.split('?')[0]
            const isActive =
              location.pathname === itemPath || location.pathname.startsWith(`${itemPath}/`)
            const disabled = item.href === '/quant/risk'
            return (
              <Link
                key={item.href}
                to={item.href}
                onClick={(event) => {
                  if (disabled) event.preventDefault()
                }}
                className={cn(
                  'flex min-w-max items-center gap-2 border-r border-[#34342d] px-3 text-[11px] uppercase tracking-[0.1em] transition-colors',
                  isActive
                    ? 'bg-[#8f1d1b] text-[#fffaf0]'
                    : 'text-[#cfcabe] hover:bg-[#22221d] hover:text-[#d0a35a]',
                  disabled &&
                    'cursor-not-allowed opacity-40 hover:bg-transparent hover:text-[#cfcabe]'
                )}
              >
                <span
                  className={cn(
                    'border px-1.5 py-0.5 text-[10px] font-semibold',
                    isActive ? 'border-white/60 text-white' : 'border-[#c28a2c]/70 text-[#c28a2c]'
                  )}
                >
                  {item.keyLabel}
                </span>
                <span className="font-semibold">{item.code}</span>
                <span className="text-[#8f8a7a]">{item.label}</span>
              </Link>
            )
          })}
          <div className="ml-auto hidden items-center gap-4 px-3 text-[10px] uppercase tracking-[0.14em] text-[#777264] lg:flex">
            <span>
              Session <span className="text-[#3aa76d]">Connected</span>
            </span>
            <span>
              Mode <span className="text-[#c28a2c]">Four-panel</span>
            </span>
          </div>
        </nav>
      </header>

      <main className="min-h-0 flex-1 overflow-hidden">{children}</main>
    </div>
  )
}
