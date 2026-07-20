import katex from 'katex'
import 'katex/dist/katex.min.css'
import {
  type CSSProperties,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'

import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { MoneyDisplayParts } from '@/components/common/MoneyParts'
import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'
import { cn } from '../../lib/utils'

import { getPresentedFactDisplay } from './factDisplayPresenter'
import { formatFactHoverTime } from './factHoverCopy'

interface FactSpanProps {
  fact: FactRow
  verification?: VerifiedClaim | null
  onSelect?: (factId: string) => void
  selected?: boolean
  className?: string
  hoverScale?: number
  hoverTone?: FactHoverTone
  /**
   * Pins the source card open as a static, always-visible popover anchored
   * below the number (no hover required). Used for showcase surfaces.
   */
  pinned?: boolean
}

const HOVER_SHOW_MS = 200

const verificationUnderline = (v: VerifiedClaim | null | undefined): string => {
  if (!v) return 'decoration-zinc-300'
  if (v.confidence >= 0.9) return 'decoration-vestry-accent'
  if (v.confidence >= 0.7) return 'decoration-amber-400'
  return 'decoration-red-400'
}

const friendlyCalculationMethods = new Map([
  [
    'Sum of read-only expense transactions in the requested period',
    'Total expense amount in the selected period',
  ],
  ['Ledger expense transaction amount', 'Recorded expense amount'],
  ['Ledger account current balance', 'Current account balance'],
  ['Pending statement due or profile-based next statement forecast', 'Next card repayment amount'],
  ['Ledger subscription recurring amount', 'Recurring subscription amount'],
  ['Conservative duplicate subscription detection', 'Potential duplicate subscription amount'],
  ['Open-cycle credit card statement forecast', 'Open-cycle statement forecast'],
  [
    'Existing closed credit card statement less recorded payments',
    'Remaining amount due on closed statement',
  ],
  ['Upcoming payment obligation from ledger records', 'Upcoming payment amount'],
  [
    'Sum of upcoming payment obligations by source type and currency',
    'Upcoming payment total by type',
  ],
])

const friendlyToolNames = new Map([
  ['quant_get_expenses', 'Expense breakdown lookup'],
  ['ledger_recent_spending_read', 'Recent spending lookup'],
  ['ledger_accounts_read', 'Account summary lookup'],
  ['ledger_subscriptions_read', 'Subscription summary lookup'],
  ['ledger_card_statement_read', 'Credit card statement preview'],
  ['ledger_upcoming_payments_read', 'Upcoming payments lookup'],
])

const friendlyFieldPath = (value: string): string | null => {
  const patterns: [RegExp, string][] = [
    [/^expense_breakdown\.total_expense$/, 'Total expense amount'],
    [/^expense_breakdown\.categories\.\d+\.amount$/, 'Category expense amount'],
    [/^expense_breakdown\.categories\.\d+\.share_pct$/, 'Category share of expense'],
    [/^expense_breakdown\.trend\.\d+\.amount$/, 'Monthly expense amount'],
    [/^currency_totals\.\d+\.amount$/, 'Currency total amount'],
    [/^items\.\d+\.amount$/, 'Transaction amount'],
    [/^accounts\.\d+\.current_balance$/, 'Account current balance'],
    [/^accounts\.\d+\.repayment_summary\.amount_due$/, 'Card amount due'],
    [/^subscriptions\.\d+\.amount$/, 'Subscription amount'],
    [/^duplicate_groups\.\d+\.subscriptions\.\d+\.amount$/, 'Duplicate candidate amount'],
    [/^cards\.\d+\.forecast\.statement_amount$/, 'Forecast statement amount'],
    [/^cards\.\d+\.forecast\.new_charges$/, 'Open-cycle new charges'],
    [/^cards\.\d+\.pending_statement\.remaining_due$/, 'Pending statement remaining due'],
    [/^obligations\.\d+\.amount$/, 'Payment amount'],
    [/^summary\.\d+\.amount$/, 'Summary total amount'],
  ]

  return patterns.find(([pattern]) => pattern.test(value))?.[1] ?? null
}

const humanizeFactPath = (value: string): string =>
  friendlyFieldPath(value) ??
  value
    .split('.')
    .filter((part) => !/^\d+$/.test(part))
    .map((part) => {
      const knownLabels = new Map([
        ['category_allocations', 'Category allocation'],
        ['monthly_income_mean', 'Monthly income mean'],
        ['current_budget', 'Current budget'],
        ['proposed_budget', 'Proposed budget'],
        ['category_buffer', 'Category buffer'],
        ['summary', 'Summary'],
        ['mean', 'Mean'],
        ['p75', 'P75'],
        ['p90', 'P90'],
        ['p95', 'P95'],
        ['sd', 'SD'],
        ['cv', 'CV'],
      ])
      return knownLabels.get(part) ?? part.replace(/_/g, ' ')
    })
    .join(' / ')

const humanizeToolName = (value: string): string =>
  friendlyToolNames.get(value) ??
  value
    .replace(/^propose_/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase())

const humanizeMethod = (value: string): string =>
  friendlyCalculationMethods.get(value) ?? value.trim().replace(/^\w/, (char) => char.toUpperCase())

type FactHoverRow = {
  label: string
  value?: string
  tone?: 'default' | 'formula'
  hidden?: boolean
  /** Render the value through MoneyDisplayParts (de-emphasised currency unit). */
  money?: boolean
}
type FactHoverGroup = { title: string; rows: FactHoverRow[] }
type FactHoverHeader = {
  title: string
  subtitle?: string
}

const compactFactHoverRows = (rows: Array<FactHoverRow | null>): FactHoverRow[] =>
  rows.filter((row): row is FactHoverRow => row !== null)

const ACCOUNT_NAME_SEPARATOR = /\s·\s/

const accountNameList = (value: string): string[] =>
  value
    .split(ACCOUNT_NAME_SEPARATOR)
    .map((part) => part.trim())
    .filter(Boolean)

const hasVisibleRows = (group: FactHoverGroup): boolean => group.rows.some((row) => !row.hidden)

const titleCase = (value: string): string =>
  value.trim().replace(/^\w/, (char) => char.toUpperCase())

const sentenceCase = (value: string): string => {
  const cleaned = value.trim().replace(/_/g, ' ')
  return cleaned.replace(/^\w/, (char) => char.toUpperCase())
}

const structuredCalculationRows = (method: string): FactHoverRow[] => {
  const parts = method
    .split(';')
    .map((part) => part.trim())
    .filter(Boolean)
  if (parts.length < 2 || !parts.every((part) => part.includes('='))) {
    return []
  }

  return parts
    .map((part): FactHoverRow | null => {
      const [rawKey, ...rawValueParts] = part.split('=')
      if (!rawKey) return null
      const label = sentenceCase(rawKey)
      const value = rawValueParts.join('=').trim()
      return label && value ? { label, value: value.replace(/_/g, ' ') } : null
    })
    .filter((row): row is FactHoverRow => row !== null)
}

const stringFromFactMetadata = (fact: FactRow, key: string): string | null => {
  const value = fact.metadata?.[key]
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

const displayStringFromFactMetadata = (fact: FactRow, key: string): string | null => {
  const value = fact.metadata?.[key]
  if (typeof value === 'string') {
    return value.trim() ? value.trim() : null
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    return String(value)
  }
  return null
}

const transactionDateFromFact = (fact: FactRow): string | null => {
  return stringFromFactMetadata(fact, 'transaction_date')
}

const isLedgerRecentSpendingFact = (fact: FactRow): boolean =>
  fact.tool_name === 'ledger_recent_spending_read' ||
  fact.api_endpoint === 'GET /transactions/recent-spending'

const isRecentSpendingItemFact = (fact: FactRow): boolean =>
  fact.group === 'recent_spending_items' || Boolean(fact.field_path?.startsWith('items.'))

const isRecentSpendingSummaryFact = (fact: FactRow): boolean =>
  fact.group === 'recent_spending_summary' ||
  Boolean(fact.field_path?.startsWith('currency_totals.'))

const expenseMetricTypeFromFact = (fact: FactRow): string | null => {
  return stringFromFactMetadata(fact, 'metric_type')
}

const expensePeriodFromFact = (fact: FactRow): string | null => {
  return stringFromFactMetadata(fact, 'period')
}

const expenseCategoryFromFact = (fact: FactRow): string | null => {
  return stringFromFactMetadata(fact, 'category') ?? stringFromFactMetadata(fact, 'categories')
}

const expenseHoverTitle = (fact: FactRow): string | null => {
  const metricType = expenseMetricTypeFromFact(fact) ?? fact.group ?? ''
  if (metricType === 'monthly_expense') return 'Monthly expense'
  if (metricType === 'expense_trend') return 'Monthly expense'
  if (metricType === 'expense_category') return 'Expense'
  if (metricType === 'expense_share') return 'Expense share'
  if (metricType === 'expense_total') return 'Total expense'
  if (fact.field_path?.startsWith('expense_breakdown.trend.')) return 'Monthly expense'
  if (fact.field_path?.startsWith('expense_breakdown.categories.')) return 'Expense'
  if (fact.field_path === 'expense_breakdown.total_expense') return 'Total expense'
  return null
}

const recentSpendingPeriodFromFact = (fact: FactRow): string | null => {
  const start = stringFromFactMetadata(fact, 'period_start_date')
  const end = stringFromFactMetadata(fact, 'period_end_date')
  if (start && end) {
    return start === end ? start : `${start} to ${end}`
  }
  if (start) return `From ${start}`
  if (end) return `Through ${end}`
  const mode = stringFromFactMetadata(fact, 'period_mode')
  if (mode === 'this_week') return 'This week'
  if (mode === 'recent') return 'Recent transactions'
  return null
}

// Long descriptive labels read better as a concise title + a qualifier on the
// meta line below. Split on a trailing parenthetical or the first comma.
const splitFactLabel = (label: string): FactHoverHeader => {
  const trimmed = label.trim()
  const paren = trimmed.match(/^(.+?)\s*\(([^)]+)\)\s*$/)
  if (paren?.[1] && paren[2]) {
    return { title: paren[1].trim(), subtitle: paren[2].trim() }
  }
  const comma = trimmed.indexOf(',')
  if (comma > 0 && comma < trimmed.length - 1) {
    return {
      title: trimmed.slice(0, comma).trim(),
      subtitle: trimmed.slice(comma + 1).trim(),
    }
  }
  return { title: trimmed }
}

// Canonical money rendering uses a trailing currency code ("31,800 HKD"), so
// the unit can be de-emphasised by MoneyDisplayParts. Build that from the
// numeric value + currency; fall back to the raw display string otherwise.
const factMoneySuffix = (fact: FactRow): string | null => {
  if (typeof fact.numeric_value !== 'number' || !fact.currency) return null
  const sign = fact.numeric_value < 0 ? '-' : ''
  const formatted = Math.abs(fact.numeric_value).toLocaleString('en-US', {
    maximumFractionDigits: 2,
  })
  return `${sign}${formatted} ${fact.currency}`
}

const factHoverHeader = (fact: FactRow): FactHoverHeader => {
  const presentedDisplay = isLedgerRecentSpendingFact(fact) ? null : getPresentedFactDisplay(fact)
  if (presentedDisplay) {
    return { title: presentedDisplay.title }
  }

  if (!isLedgerRecentSpendingFact(fact)) {
    const title = expenseHoverTitle(fact)
    if (title) {
      return { title, subtitle: expenseCategoryFromFact(fact) ?? undefined }
    }
    return splitFactLabel(fact.label)
  }

  if (isRecentSpendingSummaryFact(fact)) {
    return { title: 'Spending total' }
  }

  if (!isRecentSpendingItemFact(fact)) {
    return { title: 'Transaction' }
  }

  return {
    title: titleCase(stringFromFactMetadata(fact, 'transaction_type') ?? 'Expense'),
  }
}

const latexCalculationRows = new Map<string, FactHoverRow[]>([
  [
    'Sum of asset account balances',
    [{ label: 'Formula', value: String.raw`A=\sum_{i=1}^{n}a_i`, tone: 'formula' }],
  ],
  [
    'Sum of cash and demand-deposit balances',
    [{ label: 'Formula', value: String.raw`L=\sum_{i=1}^{n}c_i`, tone: 'formula' }],
  ],
  [
    'Sum of non-cash, interest-bearing balances',
    [{ label: 'Formula', value: String.raw`I=\sum_{i=1}^{n}m_i`, tone: 'formula' }],
  ],
  [
    'Sum of outstanding credit balances',
    [{ label: 'Formula', value: String.raw`D=\sum_{i=1}^{n}d_i`, tone: 'formula' }],
  ],
  [
    'Sum of all expense transactions',
    [{ label: 'Formula', value: String.raw`E=\sum_{i=1}^{n}e_i`, tone: 'formula' }],
  ],
  [
    'Running sum, month to date',
    [{ label: 'Formula', value: String.raw`E_{\mathrm{MTD}}=\sum_{t=1}^{d}e_t`, tone: 'formula' }],
  ],
  [
    'total assets − total liabilities',
    [{ label: 'Formula', value: String.raw`NW=A-D`, tone: 'formula' }],
  ],
  ['income − spending', [{ label: 'Formula', value: String.raw`NCF=Y-E`, tone: 'formula' }]],
  [
    'net cash flow ÷ income',
    [{ label: 'Formula', value: String.raw`s=\frac{NCF}{Y}`, tone: 'formula' }],
  ],
  [
    'liquid assets ÷ monthly spending',
    [{ label: 'Formula', value: String.raw`R=\frac{L}{E_m}`, tone: 'formula' }],
  ],
  [
    'liquid assets ÷ monthly deficit',
    [{ label: 'Formula', value: String.raw`R=\frac{L}{\Delta_m}`, tone: 'formula' }],
  ],
  [
    'three months × monthly spending',
    [{ label: 'Formula', value: String.raw`F=3E_m`, tone: 'formula' }],
  ],
  [
    'liquid balance − reserve floor',
    [{ label: 'Formula', value: String.raw`S=L-F`, tone: 'formula' }],
  ],
  [
    'current liquid − lean trip cost',
    [
      {
        label: 'Formula',
        value: String.raw`L_{\mathrm{post}}=L-C_{\mathrm{lean}}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'current liquid − planned trip cost',
    [
      {
        label: 'Formula',
        value: String.raw`L_{\mathrm{post}}=L-C_{\mathrm{plan}}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'current liquid − premium trip cost',
    [
      {
        label: 'Formula',
        value: String.raw`L_{\mathrm{post}}=L-C_{\mathrm{premium}}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'post-lean liquid ÷ monthly spending',
    [
      {
        label: 'Formula',
        value: String.raw`R_{\mathrm{lean}}=\frac{L_{\mathrm{post}}}{E_m}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'post-standard liquid ÷ monthly spending',
    [
      {
        label: 'Formula',
        value: String.raw`R_{\mathrm{std}}=\frac{L_{\mathrm{post}}}{E_m}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'post-premium liquid ÷ monthly spending',
    [
      {
        label: 'Formula',
        value: String.raw`R_{\mathrm{premium}}=\frac{L_{\mathrm{post}}}{E_m}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'planned budget ÷ 10 days',
    [{ label: 'Formula', value: String.raw`b_d=\frac{B}{10}`, tone: 'formula' }],
  ],
  [
    'cash balances above transactional float',
    [
      {
        label: 'Formula',
        value: String.raw`C_{\mathrm{idle}}=C-C_{\mathrm{float}}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'idle cash × time-deposit rate',
    [
      {
        label: 'Formula',
        value: String.raw`OC=C_{\mathrm{idle}}\times r_{\mathrm{TD}}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'annual opportunity cost ÷ 12',
    [{ label: 'Formula', value: String.raw`OC_m=\frac{OC}{12}`, tone: 'formula' }],
  ],
  [
    'idle cash − reserve floor',
    [
      {
        label: 'Formula',
        value: String.raw`D_{\mathrm{deploy}}=C_{\mathrm{idle}}-F`,
        tone: 'formula',
      },
    ],
  ],
  [
    'Tranche A × time-deposit rate',
    [{ label: 'Formula', value: String.raw`Y_A=T_A\times r_{\mathrm{TD}}`, tone: 'formula' }],
  ],
  [
    'Tranche B × (1 + 7%)^5',
    [{ label: 'Formula', value: String.raw`FV_B=T_B(1+0.07)^5`, tone: 'formula' }],
  ],
  [
    '(Tranche A × deposit rate + Tranche B × index rate) ÷ deployable surplus',
    [
      {
        label: 'Formula',
        value: String.raw`r_p=\frac{T_A r_{\mathrm{TD}}+T_B r_{\mathrm{idx}}}{S_{\mathrm{deploy}}}`,
        tone: 'formula',
      },
    ],
  ],
  [
    'near-term tranche; locked 12 months at time-deposit rate',
    [
      { label: 'Formula', value: String.raw`T_A=C_{\mathrm{near}}`, tone: 'formula' },
      { label: 'Window', value: '12-month lock' },
    ],
  ],
  [
    'long-term tranche; 3–5 year horizon at index expected return',
    [
      { label: 'Formula', value: String.raw`T_B=C_{\mathrm{long}}`, tone: 'formula' },
      { label: 'Window', value: '3-5 year horizon' },
    ],
  ],
])

const factCalculationRows = (fact: FactRow): FactHoverRow[] => {
  const method = fact.calculation_method?.trim() ?? ''
  if (method === 'mean') {
    return [
      {
        label: 'Formula',
        value: String.raw`\bar{x}=\frac{1}{n}\sum_{i=1}^{n}x_i`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Complete historical months' },
    ]
  }
  if (method === 'percentile:p75') {
    return [
      { label: 'Formula', value: String.raw`P_{75}=Q(0.75)`, tone: 'formula' },
      { label: 'Window', value: 'Complete historical months' },
    ]
  }
  if (method === 'percentile:p90') {
    return [
      { label: 'Formula', value: String.raw`P_{90}=Q(0.90)`, tone: 'formula' },
      { label: 'Window', value: 'Complete historical months' },
    ]
  }
  if (method === 'current_budget') {
    return [
      {
        label: 'Formula',
        value: String.raw`B_{\mathrm{before}}=\mathrm{active\ budget\ cap}`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Current proposal month' },
    ]
  }
  if (method === 'sum_targets_plus_buffer') {
    return [
      {
        label: 'Formula',
        value: String.raw`B_{\mathrm{after}}=\sum \mathrm{targets}+\mathrm{buffer}`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Proposed budget month' },
    ]
  }
  if (method === 'p90_tail_reserve') {
    return [
      {
        label: 'Formula',
        value: String.raw`\mathrm{buffer}\geq\max(0,P_{90}-\mathrm{target})`,
        tone: 'formula',
      },
      { label: 'Window', value: 'Proposed budget month' },
    ]
  }
  const latexRows = latexCalculationRows.get(method)
  if (latexRows) {
    return latexRows
  }
  const structuredRows = structuredCalculationRows(method)
  if (structuredRows.length > 0) {
    return structuredRows
  }
  return fact.calculation_method ? [{ label: 'Calculation', value: humanizeMethod(method) }] : []
}

const FactFormula = ({
  tex,
  tone = 'light',
}: {
  tex: string
  tone?: 'light' | 'dark' | 'glass'
}) => {
  const html = useMemo(
    () => katex.renderToString(tex, { displayMode: true, throwOnError: false }),
    [tex]
  )

  return (
    <div
      className={cn(
        'rounded-sm px-2 py-1 text-center text-[11px] [&_.katex-display]:my-0 [&_.katex]:text-[1em]',
        tone === 'light' && 'bg-zinc-50 text-zinc-800',
        tone === 'dark' && 'bg-white/[0.06] text-zinc-100 ring-1 ring-white/10',
        tone === 'glass' && 'bg-white/[0.08] text-zinc-100 ring-1 ring-white/10'
      )}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

const verificationConfidenceLevel = (confidence: number): MatchConfidence => {
  if (confidence >= 0.9) return 'high'
  if (confidence >= 0.7) return 'medium'
  return 'low'
}

export const FactVerificationIndicator = ({ verification }: { verification: VerifiedClaim }) => {
  const percent = Math.round(verification.confidence * 100)
  const label = `${percent}% ${verification.match_type}`
  return (
    <ConfidenceMeter
      level={verificationConfidenceLevel(verification.confidence)}
      percent={percent}
      title={label}
      aria-label={label}
    />
  )
}

/**
 * The fact source popover body — the exact card shown on hover. Extracted so it
 * can be reused statically (e.g. landing spotlights) without duplicating style.
 */
export type FactHoverTone = 'light' | 'dark' | 'glass'

const FACT_HOVER_TONES: Record<
  FactHoverTone,
  {
    surface: string
    title: string
    subtitle: string
    groupLabel: string
    divider: string
    rowLabel: string
    rowValue: string
  }
> = {
  light: {
    surface:
      'border border-zinc-100 bg-white text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)]',
    title: 'text-zinc-900',
    subtitle: 'text-zinc-500',
    groupLabel: 'text-zinc-400',
    divider: 'bg-zinc-100',
    rowLabel: 'text-zinc-400',
    rowValue: 'text-zinc-700',
  },
  dark: {
    surface:
      'bg-zinc-900 text-zinc-100 shadow-[0_2px_8px_rgba(0,0,0,0.5),0_20px_52px_-12px_rgba(0,0,0,0.7),inset_0_0_0_1px_rgba(255,255,255,0.04),inset_0_1px_0_rgba(255,255,255,0.07)]',
    title: 'text-white',
    subtitle: 'text-zinc-400',
    groupLabel: 'text-zinc-500',
    divider: 'bg-white/10',
    rowLabel: 'text-zinc-500',
    rowValue: 'text-zinc-200',
  },
  glass: {
    surface:
      'border border-white/10 bg-zinc-950/48 text-zinc-100 shadow-[0_18px_54px_-18px_rgba(0,0,0,0.75),inset_0_1px_0_rgba(255,255,255,0.12)] backdrop-blur-2xl backdrop-saturate-150',
    title: 'text-white',
    subtitle: 'text-zinc-300/80',
    groupLabel: 'text-zinc-300/45',
    divider: 'bg-white/12',
    rowLabel: 'text-zinc-300/45',
    rowValue: 'text-zinc-100/90',
  },
}

export const FactHoverCard = ({
  fact,
  verification,
  className,
  tone = 'light',
}: {
  fact: FactRow
  verification?: VerifiedClaim | null
  className?: string
  tone?: FactHoverTone
}) => {
  const t = FACT_HOVER_TONES[tone]
  const timeStr = formatFactHoverTime(fact.query_timestamp)
  const header = factHoverHeader(fact)
  const presentedDisplay = isLedgerRecentSpendingFact(fact) ? null : getPresentedFactDisplay(fact)
  const transactionDescription = stringFromFactMetadata(fact, 'transaction_description')
  const accountName = stringFromFactMetadata(fact, 'account_name')
  const transactionDate = transactionDateFromFact(fact)
  const recentSpendingPeriod = recentSpendingPeriodFromFact(fact)
  const expensePeriod = expensePeriodFromFact(fact) ?? recentSpendingPeriod
  const expenseCategory = expenseCategoryFromFact(fact)
  const transactionCount = displayStringFromFactMetadata(fact, 'transaction_count')
  const accountCount = displayStringFromFactMetadata(fact, 'account_count')
  const matchQuery = stringFromFactMetadata(fact, 'match_query')
  const summaryCurrency = isRecentSpendingSummaryFact(fact)
    ? stringFromFactMetadata(fact, 'currency')
    : null
  const budgetGroups: FactHoverGroup[] = (
    presentedDisplay
      ? [
          {
            title: 'Value',
            rows: [
              { label: 'Amount', value: factMoneySuffix(fact) ?? fact.display_value, money: true },
            ],
          },
          {
            title: 'Meta',
            rows: presentedDisplay.meta,
          },
        ]
      : [
          {
            title: 'Value',
            rows: compactFactHoverRows([
              transactionDescription
                ? { label: 'Description', value: transactionDescription }
                : null,
              { label: 'Amount', value: factMoneySuffix(fact) ?? fact.display_value, money: true },
              accountCount ? { label: 'Accounts', value: accountCount } : null,
              transactionCount ? { label: 'Transactions', value: transactionCount } : null,
              summaryCurrency ? { label: 'Currency', value: summaryCurrency } : null,
            ]),
          },
          {
            title: 'Source',
            rows: compactFactHoverRows([
              accountName ? { label: 'Account', value: accountName } : null,
              transactionDate ? { label: 'Date', value: transactionDate } : null,
              expensePeriod ? { label: 'Period', value: expensePeriod } : null,
              matchQuery ? { label: 'Query', value: matchQuery } : null,
              expenseCategory ? { label: 'Category', value: expenseCategory } : null,
              timeStr ? { label: 'Captured', value: timeStr, hidden: true } : null,
            ]),
          },
          {
            title: 'Method',
            rows: compactFactHoverRows([
              ...factCalculationRows(fact),
              fact.field_path ? { label: 'Field', value: humanizeFactPath(fact.field_path) } : null,
              fact.tool_name ? { label: 'Tool', value: humanizeToolName(fact.tool_name) } : null,
            ]),
          },
        ]
  ).filter(hasVisibleRows)

  return (
    <div className={cn('w-64 rounded-[14px] p-0 text-left', t.surface, className)}>
      <div className="flex flex-col px-3 py-2.5">
        <div className="pt-0.5 pb-1">
          <div className="flex items-center justify-between gap-2.5">
            <span className={cn('block min-w-0 flex-1 truncate text-[11px] font-medium', t.title)}>
              {header.title}
            </span>
            {verification ? <FactVerificationIndicator verification={verification} /> : null}
          </div>
          {header.subtitle && (
            <p className={cn('mt-1 min-w-0 truncate text-[10px]', t.subtitle)}>{header.subtitle}</p>
          )}
        </div>
        <div className="flex flex-col py-1.5">
          {budgetGroups.map((group) => (
            <section key={group.title} className="py-1.5">
              <div className="flex items-center gap-2 pb-1">
                <p className={cn('shrink-0 text-[10px] font-medium tracking-normal', t.groupLabel)}>
                  {group.title}
                </p>
                <div className={cn('h-px min-w-0 flex-1', t.divider)} />
              </div>
              <dl className="flex flex-col">
                {group.rows.map((item) => {
                  const accountItems =
                    item.label === 'Account' && item.value ? accountNameList(item.value) : null

                  return (
                    <div key={item.label} className={cn('py-0.5', item.hidden && 'hidden')}>
                      {accountItems && accountItems.length > 0 ? (
                        <div className="flex items-start justify-between gap-3">
                          <dt className={cn('shrink-0 text-[11px]', t.rowLabel)}>{item.label}</dt>
                          <dd className={cn('max-w-[9.5rem] text-right text-[11px]', t.rowValue)}>
                            <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
                              {accountItems.map((name) => (
                                <li key={name}>{name}</li>
                              ))}
                            </ul>
                          </dd>
                        </div>
                      ) : item.tone === 'formula' ? (
                        <div className="flex flex-col gap-1">
                          <dt className={cn('text-[11px]', t.rowLabel)}>{item.label}</dt>
                          <dd>
                            <FactFormula tex={item.value ?? ''} tone={tone} />
                          </dd>
                        </div>
                      ) : (
                        <div className="flex items-baseline justify-between gap-3">
                          <dt className={cn('text-[11px]', t.rowLabel)}>{item.label}</dt>
                          <dd
                            className={cn(
                              'max-w-[9.5rem] text-right text-[11px] tabular-nums',
                              t.rowValue
                            )}
                          >
                            {item.money ? <MoneyDisplayParts value={item.value} /> : item.value}
                          </dd>
                        </div>
                      )}
                    </div>
                  )
                })}
              </dl>
            </section>
          ))}
        </div>
      </div>
    </div>
  )
}

export const FactSpan = ({
  fact,
  verification,
  onSelect,
  selected = false,
  className,
  hoverScale = 1,
  hoverTone = 'light',
  pinned = false,
}: FactSpanProps) => {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const cardRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [cardStyle, setCardStyle] = useState<CSSProperties>({})
  const showTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const clearShowTimer = useCallback(() => {
    if (showTimerRef.current) {
      clearTimeout(showTimerRef.current)
      showTimerRef.current = null
    }
  }, [])

  const scheduleShow = useCallback(() => {
    clearShowTimer()
    showTimerRef.current = setTimeout(() => {
      showTimerRef.current = null
      setOpen(true)
    }, HOVER_SHOW_MS)
  }, [clearShowTimer])

  const hideCard = useCallback(() => {
    clearShowTimer()
    setOpen(false)
  }, [clearShowTimer])

  useEffect(() => () => clearShowTimer(), [clearShowTimer])

  const isOpen = pinned || open

  const updatePosition = useCallback(() => {
    if (!triggerRef.current) {
      return
    }

    const rect = triggerRef.current.getBoundingClientRect()
    const card = cardRef.current
    const gap = 8
    const margin = 12
    const scale = Number.isFinite(hoverScale) && hoverScale > 0 ? hoverScale : 1
    const viewportWidth = window.innerWidth
    const viewportHeight = window.innerHeight
    const unscaledWidth = card?.offsetWidth || 256
    const unscaledMeasuredHeight = card?.offsetHeight || 140
    const width = unscaledWidth * scale
    const measuredHeight = unscaledMeasuredHeight * scale
    const maxVisualHeight = Math.max(120, viewportHeight - margin * 2)
    const maxHeight = maxVisualHeight / scale
    const height = Math.min(measuredHeight, maxVisualHeight)
    const maxLeft = viewportWidth - margin - width
    const left = Math.max(margin, Math.min(rect.left, maxLeft))
    const belowTop = rect.bottom + gap
    const aboveTop = rect.top - gap - height
    const fitsBelow = belowTop + height <= viewportHeight - margin
    const fitsAbove = aboveTop >= margin
    let top: number

    if (fitsBelow) {
      top = belowTop
    } else if (fitsAbove) {
      top = aboveTop
    } else {
      const spaceBelow = viewportHeight - rect.bottom - gap
      const preferredTop = spaceBelow >= rect.top ? belowTop : aboveTop
      top = Math.max(margin, Math.min(preferredTop, viewportHeight - margin - height))
    }

    setCardStyle({
      position: 'fixed',
      top,
      left,
      width: 'min(16rem, calc(100vw - 1.5rem))',
      maxHeight,
      overflowY: measuredHeight > maxVisualHeight ? 'auto' : 'visible',
      overscrollBehavior: 'contain',
      zIndex: 100,
      ...(scale !== 1
        ? {
            transform: `scale(${scale})`,
            transformOrigin: 'top left',
          }
        : null),
    })
  }, [hoverScale])

  useLayoutEffect(() => {
    if (isOpen) {
      updatePosition()
    }
  }, [isOpen, updatePosition])

  useEffect(() => {
    if (!isOpen) {
      return
    }
    // Pinned cards track the number on scroll/resize; transient hover cards
    // simply dismiss so they never end up detached from the page.
    const handler = pinned ? () => updatePosition() : () => setOpen(false)
    window.addEventListener('scroll', handler, true)
    window.addEventListener('resize', handler)
    return () => {
      window.removeEventListener('scroll', handler, true)
      window.removeEventListener('resize', handler)
    }
  }, [isOpen, pinned, updatePosition])

  // The pinned card mounts while the section's entrance animation (ScrollReveal
  // transform) is still running, so a one-shot position would land misaligned.
  // Re-measure every frame until the trigger's box settles, then idle.
  useEffect(() => {
    if (!pinned) {
      return
    }
    let frame = 0
    let stableFrames = 0
    let lastKey = ''
    const tick = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      const key = rect ? `${Math.round(rect.top)}:${Math.round(rect.left)}` : ''
      stableFrames = key === lastKey ? stableFrames + 1 : 0
      lastKey = key
      updatePosition()
      if (stableFrames < 8) {
        frame = window.requestAnimationFrame(tick)
      }
    }
    frame = window.requestAnimationFrame(tick)
    return () => window.cancelAnimationFrame(frame)
  }, [pinned, updatePosition])

  const hoverId = `fact-hover-${fact.id}`

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        data-fact-id={fact.id}
        aria-describedby={isOpen ? hoverId : undefined}
        onClick={() => onSelect?.(fact.id)}
        onMouseEnter={pinned ? undefined : scheduleShow}
        onMouseLeave={pinned ? undefined : hideCard}
        className={cn(
          'inline rounded-sm text-zinc-900 tabular-nums underline underline-offset-2 transition-colors',
          verificationUnderline(verification),
          'hover:decoration-zinc-700 focus-visible:outline-none focus-visible:decoration-zinc-900',
          (selected || isOpen) && 'decoration-zinc-900',
          className
        )}
      >
        {fact.display_value}
      </button>
      {isOpen &&
        createPortal(
          <div
            ref={cardRef}
            id={hoverId}
            role="tooltip"
            style={cardStyle}
            className="pointer-events-none w-64 max-w-[calc(100vw-1.5rem)]"
          >
            <FactHoverCard
              fact={fact}
              verification={verification}
              tone={hoverTone}
              className="w-full"
            />
          </div>,
          document.body
        )}
    </>
  )
}
