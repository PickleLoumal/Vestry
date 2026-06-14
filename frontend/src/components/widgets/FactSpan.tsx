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

import { StatementStatusIcon } from '@/components/accounts/StatementStatusIcon'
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
}
type FactHoverGroup = { title: string; rows: FactHoverRow[] }
type FactHoverHeader = {
  title: string
  subtitle?: string
}

const compactFactHoverRows = (rows: Array<FactHoverRow | null>): FactHoverRow[] =>
  rows.filter((row): row is FactHoverRow => row !== null)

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

const factHoverHeader = (fact: FactRow): FactHoverHeader => {
  const presentedDisplay = getPresentedFactDisplay(fact)
  if (presentedDisplay) {
    return { title: presentedDisplay.title }
  }

  if (!isLedgerRecentSpendingFact(fact)) {
    const title = expenseHoverTitle(fact)
    if (title) {
      return { title, subtitle: expenseCategoryFromFact(fact) ?? undefined }
    }
    return { title: fact.label }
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
  const structuredRows = structuredCalculationRows(method)
  if (structuredRows.length > 0) {
    return structuredRows
  }
  return fact.calculation_method ? [{ label: 'Calculation', value: humanizeMethod(method) }] : []
}

const FactFormula = ({ tex }: { tex: string }) => {
  const html = useMemo(
    () => katex.renderToString(tex, { displayMode: true, throwOnError: false }),
    [tex]
  )

  return (
    <div
      className="rounded-sm bg-zinc-50 px-2 py-1 text-center text-[11px] text-zinc-800 [&_.katex-display]:my-0 [&_.katex]:text-[1em]"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

const FactVerificationRing = ({ verification }: { verification: VerifiedClaim }) => {
  const percent = Math.round(verification.confidence * 100)
  const status = percent >= 100 ? 'paid' : percent <= 0 ? 'open' : 'partially_paid'
  return (
    <span
      className="inline-flex shrink-0 items-center justify-start gap-1.5"
      title={`${percent}% ${verification.match_type}`}
      aria-label={`${percent}% ${verification.match_type}`}
    >
      <StatementStatusIcon
        progressPercent={percent}
        status={status}
        size={15.5}
        radius={5.6}
        strokeWidth={1.25}
        badgeSize={11.5}
        badgeIconSize={9.5}
        badgeOffsetX={2.8}
        badgeOffsetY={2}
        checkStrokeWidth={3.3}
      />
      <span className="text-[10px] tabular-nums text-zinc-700">{percent}%</span>
    </span>
  )
}

export const FactSpan = ({
  fact,
  verification,
  onSelect,
  selected = false,
  className,
  hoverScale = 1,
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

  useLayoutEffect(() => {
    if (!open || !triggerRef.current) {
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
  }, [open, hoverScale])

  useEffect(() => {
    if (!open) {
      return
    }
    const close = () => setOpen(false)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  const hoverId = `fact-hover-${fact.id}`
  const timeStr = formatFactHoverTime(fact.query_timestamp)
  const header = factHoverHeader(fact)
  const presentedDisplay = getPresentedFactDisplay(fact)
  const transactionDescription = stringFromFactMetadata(fact, 'transaction_description')
  const accountName = stringFromFactMetadata(fact, 'account_name')
  const transactionDate = transactionDateFromFact(fact)
  const recentSpendingPeriod = recentSpendingPeriodFromFact(fact)
  const expensePeriod = expensePeriodFromFact(fact) ?? recentSpendingPeriod
  const expenseCategory = expenseCategoryFromFact(fact)
  const transactionCount = displayStringFromFactMetadata(fact, 'transaction_count')
  const matchQuery = stringFromFactMetadata(fact, 'match_query')
  const summaryCurrency = isRecentSpendingSummaryFact(fact)
    ? stringFromFactMetadata(fact, 'currency')
    : null
  const budgetGroups: FactHoverGroup[] = (
    presentedDisplay
      ? [
          {
            title: 'Value',
            rows: [{ label: 'Amount', value: fact.display_value }],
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
              { label: 'Amount', value: fact.display_value },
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
    <>
      <button
        ref={triggerRef}
        type="button"
        data-fact-id={fact.id}
        aria-describedby={open ? hoverId : undefined}
        onClick={() => onSelect?.(fact.id)}
        onMouseEnter={scheduleShow}
        onMouseLeave={hideCard}
        className={cn(
          'inline rounded-sm text-zinc-900 tabular-nums underline underline-offset-2 transition-colors',
          verificationUnderline(verification),
          'hover:decoration-zinc-700 focus-visible:outline-none focus-visible:decoration-zinc-900',
          selected && 'decoration-zinc-900',
          className
        )}
      >
        {fact.display_value}
      </button>
      {open &&
        createPortal(
          <div
            ref={cardRef}
            id={hoverId}
            role="tooltip"
            style={cardStyle}
            className={cn(
              'pointer-events-none w-64 rounded-md border border-zinc-100 bg-white p-0 text-zinc-900',
              'text-left shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)]'
            )}
          >
            <div className="flex flex-col px-3 py-2.5">
              <div className="pt-0.5 pb-1">
                <div className="flex items-center justify-between gap-2.5">
                  <span className="block min-w-0 flex-1 truncate text-[11px] font-medium text-zinc-900">
                    {header.title}
                  </span>
                  {verification ? <FactVerificationRing verification={verification} /> : null}
                </div>
                {header.subtitle && (
                  <p className="mt-1 min-w-0 truncate text-[10px] text-zinc-500">
                    {header.subtitle}
                  </p>
                )}
              </div>
              <div className="flex flex-col py-1.5">
                {budgetGroups.map((group) => (
                  <section key={group.title} className="py-1.5">
                    <div className="flex items-center gap-2 pb-1">
                      <p className="shrink-0 text-[10px] font-medium tracking-normal text-zinc-400">
                        {group.title}
                      </p>
                      <div className="h-px min-w-0 flex-1 bg-zinc-100" />
                    </div>
                    <dl className="flex flex-col">
                      {group.rows.map((item) => (
                        <div key={item.label} className={cn('py-0.5', item.hidden && 'hidden')}>
                          {item.tone === 'formula' ? (
                            <div className="flex flex-col gap-1">
                              <dt className="text-[11px] text-zinc-400">{item.label}</dt>
                              <dd>
                                <FactFormula tex={item.value ?? ''} />
                              </dd>
                            </div>
                          ) : (
                            <div className="flex items-baseline justify-between gap-3">
                              <dt className="text-[11px] text-zinc-400">{item.label}</dt>
                              <dd className="max-w-[9.5rem] text-right text-[11px] tabular-nums text-zinc-700">
                                {item.value}
                              </dd>
                            </div>
                          )}
                        </div>
                      ))}
                    </dl>
                  </section>
                ))}
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  )
}
