import { MoneyParts } from '@/components/common/MoneyParts'
import {
  OVERVIEW_KPI_GRID_CLASS_NAME,
  OverviewKpiCard,
  OverviewKpiValueRow,
} from '@/components/ui/OverviewKpiCard'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  Cash01Icon,
  CreditCardIcon,
  Layers01Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { AccountValueDash } from './AccountValueDash'

function KpiCard({
  label,
  icon,
  meta,
  value,
  sub,
}: {
  label: string
  icon: IconSvgElement
  meta?: string
  value: ReactNode
  sub?: { text: string; tone?: 'neutral' | 'positive' | 'negative' }
}) {
  return (
    <OverviewKpiCard label={label} titleIcon={icon} meta={meta}>
      <OverviewKpiValueRow
        value={value}
        change={
          sub ? (
            <span
              className={cn(
                'min-w-0 truncate text-muted-foreground',
                sub.tone === 'positive' && 'text-emerald-ink',
                sub.tone === 'negative' && 'text-rose-ink'
              )}
            >
              {sub.text}
            </span>
          ) : null
        }
      />
      <div className="min-h-4" aria-hidden />
    </OverviewKpiCard>
  )
}

export interface AccountsSummaryKpiRowProps {
  reportingCurrency: string
  netWorth: number | string | null
  liquidAssets: number | string | null
  /** Gross liabilities (positive magnitude preferred; abs applied for display). */
  totalLiabilities: number | string | null
  /** Total assets — used for the liabilities share footnote. */
  totalAssets?: number | string | null
  /** Total ledger accounts shown in the roster. */
  accountCount: number
  /** Optional asset / liability split for the accounts footnote. */
  assetAccountCount?: number
  liabilityAccountCount?: number
  periodChange?: number | null
}

type Tone = 'neutral' | 'positive' | 'negative'

function periodChangeSubModel(
  periodChange: number | null | undefined
): { text: string; tone: Tone } | undefined {
  if (periodChange == null) return undefined
  const positive = periodChange >= 0
  return {
    text: `${positive ? '+' : ''}${periodChange.toFixed(1)}% over last month`,
    tone: positive ? 'positive' : 'negative',
  }
}

function cashSubModel(
  liquidAssets: number | string | null,
  netWorth: number | string | null
): { text: string; tone: Tone } | undefined {
  if (liquidAssets == null || netWorth == null || Number(netWorth) <= 0) return undefined
  return { text: `${Math.round((Number(liquidAssets) / Number(netWorth)) * 100)}% of net worth`, tone: 'neutral' }
}

function liabilitiesSubModel(
  totalLiabilities: number | string | null,
  totalAssets: number | string | null | undefined
): { text: string; tone: Tone } | undefined {
  if (totalLiabilities == null) return undefined
  const magnitude = Math.abs(Number(totalLiabilities))
  if (magnitude < 1e-9) return { text: 'No liabilities', tone: 'neutral' }
  if (totalAssets != null && Number(totalAssets) > 0) {
    return {
      text: `${Math.round((magnitude / Number(totalAssets)) * 100)}% of assets`,
      tone: 'neutral',
    }
  }
  return undefined
}

function accountsSubModel(
  assetAccountCount: number | undefined,
  liabilityAccountCount: number | undefined
): { text: string; tone: Tone } | undefined {
  if (assetAccountCount == null || liabilityAccountCount == null) return undefined
  const assetLabel = assetAccountCount === 1 ? 'asset' : 'assets'
  const liabilityLabel = liabilityAccountCount === 1 ? 'liability' : 'liabilities'
  return {
    text: `${assetAccountCount} ${assetLabel} · ${liabilityAccountCount} ${liabilityLabel}`,
    tone: 'neutral',
  }
}

export function AccountsSummaryKpiRow({
  reportingCurrency,
  netWorth,
  liquidAssets,
  totalLiabilities,
  totalAssets = null,
  accountCount,
  assetAccountCount,
  liabilityAccountCount,
  periodChange,
}: AccountsSummaryKpiRowProps) {
  const moneyValue = (amount: number | string, sign = '') => (
    <MoneyParts
      amount={amount}
      currency={reportingCurrency}
      sign={sign}
      options={currencyMoneyOptions(reportingCurrency)}
      animated
      className="tabular-nums [&::part(decimal)]:opacity-50 [&::part(fraction)]:opacity-50"
      minorClassName="opacity-50"
    />
  )

  const netValue = netWorth == null ? <AccountValueDash /> : moneyValue(netWorth)
  const cashValue = liquidAssets == null ? <AccountValueDash /> : moneyValue(liquidAssets)
  const liabilitiesValue =
    totalLiabilities == null ? <AccountValueDash /> : moneyValue(
      typeof totalLiabilities === 'string' ? totalLiabilities.replace(/^-/, '') : Math.abs(totalLiabilities)
    )

  return (
    <section aria-label="Accounts summary" className={OVERVIEW_KPI_GRID_CLASS_NAME}>
      <KpiCard
        label="Net worth"
        icon={WalletCardsIcon}
        value={netValue}
        sub={periodChangeSubModel(periodChange)}
      />
      <KpiCard
        label="Cash"
        icon={Cash01Icon}
        value={cashValue}
        sub={cashSubModel(liquidAssets, netWorth)}
      />
      <KpiCard
        label="Liabilities"
        icon={CreditCardIcon}
        value={liabilitiesValue}
        sub={liabilitiesSubModel(totalLiabilities, totalAssets)}
      />
      <KpiCard
        label="Accounts"
        icon={Layers01Icon}
        value={String(accountCount)}
        sub={accountsSubModel(assetAccountCount, liabilityAccountCount)}
      />
    </section>
  )
}
