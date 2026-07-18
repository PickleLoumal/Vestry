import { Shimmer } from '@/components/ai-elements/shimmer'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type {
  FactRow,
  LogChunk,
  NormalizedToolDisplay,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { RunActivityTimeline } from './RunActivityTimeline'
import { formatRunCostSummary, resolveLlmPricingTier } from './chatStreamUtils'
import type { ReasoningDeltaEvent, RunTimelineItem, ThinkingTimelineEvent } from './types'
import { syncAnchorTailSpacerDom } from './useChatScroll'

type MetadataValue = Record<string, unknown>

type TickerValueItem = {
  ticker: string
  price?: number | null
  currency?: string | null
  change_percent?: number | null
  source?: string | null
}

type IndicatorValueItem = {
  indicator: string
  value?: number | string | null
  currency?: string | null
  /** FactRow.group from evidence; contiguous runs shape section breaks in the UI */
  group?: string | null
  metadata?: Record<string, unknown> | null
}

type ExpenseTableRow = {
  category: string
  dateRange: string | null
  amount: number | string | null
  currency: string | null
  share: number | string | null
}

type ExpenseTableData = {
  total: number | string | null
  totalCurrency: string | null
  totalDateRange: string | null
  rows: ExpenseTableRow[]
}

type AskedQuestionDisplayItem = {
  question: string
  answer: string | null
}

const readPixelHeight = (element: HTMLElement | null): number => {
  const raw = element?.style.height ?? ''
  const value = Number.parseFloat(raw)
  return Number.isFinite(value) ? value : 0
}

type ThinkingToggleMetrics = {
  scroller: HTMLElement
  reserve: HTMLElement | null
  beforeScrollTop: number
}

const captureThinkingToggleMetrics = (button: HTMLElement): ThinkingToggleMetrics | null => {
  const thinkingPanel = button.closest('[data-thinking-panel]')
  const scroller = thinkingPanel?.closest('[data-chat-scroll-container]') as HTMLElement | null
  const reserve = scroller?.querySelector('[data-chat-collapse-reserve]') as HTMLElement | null
  if (!scroller) {
    return null
  }

  return {
    scroller,
    reserve,
    beforeScrollTop: scroller.scrollTop,
  }
}

/**
 * Toggle compensation runs synchronously (layout effect) so a collapse near the
 * max scroll position cannot clamp scrollTop before the spacer is fixed up. The
 * spacer itself is recomputed with the shared absolute anchor formula — the old
 * incremental (before − delta) math drifted and silently ate the anchor scroll
 * bound whenever it clamped at 0 or a stream resize landed inside the window.
 */
const adjustThinkingToggleSpacer = (metrics: ThinkingToggleMetrics | null) => {
  if (!metrics) {
    return
  }
  const { scroller, reserve, beforeScrollTop } = metrics
  if (reserve) {
    reserve.style.height = '0px'
  }
  syncAnchorTailSpacerDom(scroller)
  scroller.scrollTop = beforeScrollTop
}

type ToolDisplayMetadata = NormalizedToolDisplay

const toStringValue = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value : null

const toNumberValue = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null

const formatMatchScore = (value: number): string => value.toFixed(2)

const formatMatchBasis = (strategy: string | null, source: string | null): string | null => {
  const labels: string[] = []
  if (source) {
    labels.push(source.replaceAll('_', ' '))
  }
  if (strategy && strategy !== source) {
    labels.push(strategy.replaceAll('_', ' '))
  }
  return labels.length > 0 ? labels.join(' / ') : null
}

const toStringArray = (value: unknown): string[] => {
  if (!Array.isArray(value)) {
    return []
  }
  return value
    .filter((item): item is string => typeof item === 'string')
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
}

const toToolDisplayMetadata = (value: unknown): ToolDisplayMetadata | null =>
  normalizeToolDisplay(value)

const uniqueStrings = (items: string[]): string[] => {
  const seen = new Set<string>()
  const unique: string[] = []
  items.forEach((item) => {
    if (!seen.has(item)) {
      unique.push(item)
      seen.add(item)
    }
  })
  return unique
}

const toRecordArray = (value: unknown): Record<string, unknown>[] => {
  if (!Array.isArray(value)) {
    return []
  }
  return value.filter(
    (item): item is Record<string, unknown> =>
      typeof item === 'object' && item !== null && !Array.isArray(item)
  )
}

const toTickerValues = (value: unknown): TickerValueItem[] =>
  toRecordArray(value)
    .map((entry) => ({
      ticker: toStringValue(entry.ticker) ?? '',
      price: toNumberValue(entry.price),
      currency: toStringValue(entry.currency),
      change_percent: toNumberValue(entry.change_percent),
      source: toStringValue(entry.source),
    }))
    .filter((entry) => entry.ticker.length > 0)

const toIndicatorValues = (value: unknown): IndicatorValueItem[] =>
  toRecordArray(value)
    .map((entry) => {
      const rawG = entry.group
      const group = typeof rawG === 'string' && rawG.trim() ? rawG.trim() : null
      const metadata = asRecord(entry.metadata)
      return {
        indicator: toStringValue(entry.indicator) ?? '',
        value:
          typeof entry.value === 'number' || typeof entry.value === 'string' ? entry.value : null,
        currency: toStringValue(entry.currency) ?? toStringValue(metadata?.currency),
        group,
        metadata,
      }
    })
    .filter((entry) => entry.indicator.length > 0)

const toAskedQuestionDisplayItems = (value: unknown): AskedQuestionDisplayItem[] => {
  const args = asRecord(value)
  if (!args) {
    return []
  }
  const questions = Array.isArray(args.questions) ? args.questions : []
  const answers = asRecord(args.answers) ?? {}
  return questions.flatMap((item): AskedQuestionDisplayItem[] => {
    const record = asRecord(item)
    const question = typeof record?.question === 'string' ? record.question.trim() : ''
    if (!question) {
      return []
    }
    const questionId =
      typeof record?.question_id === 'string' && record.question_id.trim()
        ? record.question_id.trim()
        : null
    const rawAnswer = questionId ? (answers[questionId] ?? answers[question]) : answers[question]
    const answer = typeof rawAnswer === 'string' ? rawAnswer.trim() : null
    return [{ question, answer: answer && answer.length > 0 ? answer : null }]
  })
}

const formatNumber = (value: number, options: Intl.NumberFormatOptions = {}) =>
  new Intl.NumberFormat('en-US', options).format(value)

const formatDuration = (durationMs: number): string => {
  if (!Number.isFinite(durationMs)) {
    return ''
  }
  if (durationMs >= 1000) {
    return `${formatNumber(durationMs / 1000, { maximumFractionDigits: 1 })}s`
  }
  return `${formatNumber(durationMs, { maximumFractionDigits: 0 })}ms`
}

const formatElapsedDuration = (durationMs: number): string => {
  const roundedSeconds = durationMs > 0 ? Math.max(1, Math.round(durationMs / 1000)) : 0
  const hours = Math.floor(roundedSeconds / 3600)
  const minutes = Math.floor((roundedSeconds % 3600) / 60)
  const seconds = roundedSeconds % 60
  return [
    hours > 0 ? `${hours}h` : null,
    hours > 0 || minutes > 0 ? `${minutes}m` : null,
    `${seconds}s`,
  ]
    .filter(Boolean)
    .join(' ')
}

const formatCurrencyValue = (value: number, currency?: string | null): string => {
  if (!Number.isFinite(value)) {
    return '—'
  }
  const decimals = Math.abs(value) < 1 ? 4 : 2
  if (currency) {
    try {
      return new Intl.NumberFormat('en-US', {
        style: 'currency',
        currency,
        maximumFractionDigits: decimals,
      }).format(value)
    } catch {
      // Fall through to number-only format
    }
  }
  return formatNumber(value, { maximumFractionDigits: decimals })
}

const formatPercentValue = (value: number): string => {
  if (!Number.isFinite(value)) {
    return '—'
  }
  return new Intl.NumberFormat('en-US', {
    style: 'percent',
    maximumFractionDigits: 2,
    signDisplay: 'exceptZero',
  }).format(value / 100)
}

const INDICATOR_ABBREVIATIONS: Record<string, string> = {
  cpi: 'CPI',
  gdp: 'GDP',
  yoy: 'YoY',
  mom: 'MoM',
  qoq: 'QoQ',
}

const formatIndicatorLabel = (value: string): string =>
  value
    .split('_')
    .map((part) => {
      const lower = part.toLowerCase()
      if (INDICATOR_ABBREVIATIONS[lower]) {
        return INDICATOR_ABBREVIATIONS[lower]
      }
      return `${part.charAt(0).toUpperCase()}${part.slice(1)}`
    })
    .join(' ')

/** Lowercase section titles — minimalist-typography */
const FACT_GROUP_HEADING: Record<string, string> = {
  income_total: 'income',
  income_source: 'income sources',
  income_share: 'income share',
  expense_total: 'expenses',
  expense_category: 'expense categories',
  expense_share: 'expense share',
  liquidity: 'liquidity',
  risk: 'structure',
  cashflow: 'cash flow',
}

const indicatorGroupHeading = (key: string): string =>
  FACT_GROUP_HEADING[key] ?? key.replace(/_/g, ' ').toLowerCase()

const indicatorValueToText = (item: IndicatorValueItem): string => {
  const v = item.value
  if (v == null) return '—'
  if (typeof v === 'number') return formatNumber(v)
  return v
}

const splitExpenseAmount = (
  value: number | string | null,
  currency: string | null | undefined
): { numberText: string; currency: string | null } | null => {
  const displayCurrency = currency?.trim() || null
  if (value == null) return null
  if (typeof value === 'number') {
    return {
      numberText: formatNumber(value, { maximumFractionDigits: 2 }),
      currency: displayCurrency,
    }
  }
  const trimmed = value.trim()
  if (!trimmed) {
    return null
  }

  const leadingCurrency = trimmed.match(/^([A-Z]{3})\s+(.+)$/)
  if (leadingCurrency) {
    return {
      numberText: leadingCurrency[2].trim(),
      currency: displayCurrency ?? leadingCurrency[1],
    }
  }

  const trailingCurrency = trimmed.match(/^(.+?)\s+([A-Z]{3})$/)
  if (trailingCurrency) {
    return {
      numberText: trailingCurrency[1].trim(),
      currency: displayCurrency ?? trailingCurrency[2],
    }
  }

  return { numberText: trimmed, currency: displayCurrency }
}

const renderExpenseAmount = (
  value: number | string | null,
  currency: string | null | undefined
): ReactNode => {
  const amount = splitExpenseAmount(value, currency)
  if (!amount) {
    return '—'
  }

  return (
    <span className="inline-flex items-baseline justify-end gap-1 tabular-nums">
      <span>{amount.numberText}</span>
      {amount.currency ? (
        <span className="text-[0.78em] font-medium tracking-normal">{amount.currency}</span>
      ) : null}
    </span>
  )
}

const formatExpenseShare = (value: number | string | null): string => {
  if (value == null) return '—'
  if (typeof value === 'number') {
    return `${formatNumber(value, { maximumFractionDigits: 1 })}%`
  }
  const trimmed = value.trim()
  if (trimmed.endsWith('%')) {
    return trimmed
  }
  const parsed = Number(trimmed)
  if (Number.isFinite(parsed)) {
    return `${formatNumber(parsed, { maximumFractionDigits: 1 })}%`
  }
  return trimmed
}

const stripIndicatorPrefix = (indicator: string, prefix: string): string | null => {
  const normalized = indicator.trim()
  const lower = normalized.toLowerCase()
  const normalizedPrefix = prefix.toLowerCase()
  if (!lower.startsWith(normalizedPrefix)) {
    return null
  }
  return normalized.slice(prefix.length).replace(/^:\s*/, '').trim() || null
}

const formatExpensePeriodLabel = (value: string): string => {
  const normalized = value.trim()
  if (!normalized) {
    return ''
  }
  return normalized.replace(/_to_/g, ' to ').replace(/_/g, ' ')
}

const expenseDateRangeFromMetadata = (
  metadata: Record<string, unknown> | null | undefined
): string | null => {
  if (!metadata) {
    return null
  }
  const start =
    toStringValue(metadata.period_start_date) ??
    toStringValue(metadata.start_date) ??
    toStringValue(metadata.date_start)
  const end =
    toStringValue(metadata.period_end_date) ??
    toStringValue(metadata.end_date) ??
    toStringValue(metadata.date_end)
  if (start && end) {
    return `${start} to ${end}`
  }
  if (start) {
    return `from ${start}`
  }
  if (end) {
    return `until ${end}`
  }
  const period = toStringValue(metadata.period)
  return period ? formatExpensePeriodLabel(period) : null
}

const expenseTableDataFromIndicators = (items: IndicatorValueItem[]): ExpenseTableData | null => {
  let total: number | string | null = null
  let totalCurrency: string | null = null
  let totalDateRange: string | null = null
  const rowsByCategory = new Map<string, ExpenseTableRow>()
  const categoryOrder: string[] = []

  const ensureRow = (
    category: string,
    dateRange: string | null,
    currency: string | null
  ): ExpenseTableRow => {
    const existing = rowsByCategory.get(category)
    if (existing) {
      existing.dateRange = existing.dateRange ?? dateRange
      existing.currency = existing.currency ?? currency
      return existing
    }
    const row = {
      category,
      dateRange,
      amount: null,
      currency,
      share: null,
    } satisfies ExpenseTableRow
    rowsByCategory.set(category, row)
    categoryOrder.push(category)
    return row
  }

  for (const item of items) {
    const group = item.group?.trim() || null
    const indicatorLabel = item.indicator.trim().toLowerCase()
    const dateRange = expenseDateRangeFromMetadata(item.metadata)
    const currency = item.currency?.trim() || null
    const totalLabel = stripIndicatorPrefix(item.indicator, 'Total Expense')
    if (group === 'expense_total' || indicatorLabel === 'total expense' || totalLabel != null) {
      total = item.value ?? null
      totalCurrency = totalCurrency ?? currency
      totalDateRange = totalDateRange ?? dateRange
      continue
    }

    if (group === 'expense_category') {
      const category = stripIndicatorPrefix(item.indicator, 'Expense') ?? item.indicator.trim()
      if (category) {
        ensureRow(category, dateRange, currency).amount = item.value ?? null
      }
      continue
    }

    if (group === 'expense_share') {
      const category =
        stripIndicatorPrefix(item.indicator, 'Expense Share') ?? item.indicator.trim()
      if (category) {
        ensureRow(category, dateRange, currency).share = item.value ?? null
      }
      continue
    }

    const expenseShare = stripIndicatorPrefix(item.indicator, 'Expense Share')
    if (expenseShare) {
      ensureRow(expenseShare, dateRange, currency).share = item.value ?? null
      continue
    }

    const expenseCategory = stripIndicatorPrefix(item.indicator, 'Expense')
    if (expenseCategory) {
      ensureRow(expenseCategory, dateRange, currency).amount = item.value ?? null
    }
  }

  const rows = categoryOrder
    .map((category) => rowsByCategory.get(category))
    .filter((row): row is ExpenseTableRow => row != null)
  totalCurrency = totalCurrency ?? rows.find((row) => row.currency)?.currency ?? null
  totalDateRange = totalDateRange ?? rows.find((row) => row.dateRange)?.dateRange ?? null
  if (total == null && rows.length === 0) {
    return null
  }
  return { total, totalCurrency, totalDateRange, rows }
}

const renderExpenseTable = (data: ExpenseTableData): ReactNode => {
  const showDateRange = Boolean(data.totalDateRange || data.rows.some((row) => row.dateRange))

  return (
    <div className="w-full">
      <table
        aria-label="Expense breakdown"
        className="w-full table-fixed border-separate border-spacing-0 text-[12px]"
      >
        <colgroup>
          <col className={showDateRange ? 'w-[38%]' : 'w-[58%]'} />
          {showDateRange ? <col className="w-[26%]" /> : null}
          <col className={showDateRange ? 'w-[22%]' : 'w-[24%]'} />
          <col className={showDateRange ? 'w-[14%]' : 'w-[18%]'} />
        </colgroup>
        <thead>
          <tr className="text-left text-[11px] text-zinc-500">
            <th scope="col" className="border-b border-zinc-200 pb-1.5 font-medium">
              Category
            </th>
            {showDateRange ? (
              <th scope="col" className="border-b border-zinc-200 pb-1.5 font-medium">
                Date range
              </th>
            ) : null}
            <th scope="col" className="border-b border-zinc-200 pb-1.5 text-right font-medium">
              Amount
            </th>
            <th scope="col" className="border-b border-zinc-200 pb-1.5 text-right font-medium">
              Share
            </th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row) => (
            <tr key={row.category} className="text-zinc-700">
              <th
                scope="row"
                className="border-b border-zinc-100 py-1.5 pr-4 text-left font-normal"
              >
                {row.category}
              </th>
              {showDateRange ? (
                <td className="border-b border-zinc-100 py-1.5 pr-4 text-zinc-500">
                  {row.dateRange ?? data.totalDateRange ?? '—'}
                </td>
              ) : null}
              <td className="border-b border-zinc-100 py-1.5 text-right tabular-nums">
                {renderExpenseAmount(row.amount, row.currency ?? data.totalCurrency)}
              </td>
              <td className="border-b border-zinc-100 py-1.5 pl-4 text-right tabular-nums text-zinc-500">
                {formatExpenseShare(row.share)}
              </td>
            </tr>
          ))}
          {data.total != null ? (
            <tr className="text-zinc-800">
              <th
                scope="row"
                className="border-b border-zinc-100 py-1.5 pr-4 text-left font-medium"
              >
                Total expense
              </th>
              {showDateRange ? (
                <td className="border-b border-zinc-100 py-1.5 pr-4 text-zinc-500">
                  {data.totalDateRange ?? '—'}
                </td>
              ) : null}
              <td className="border-b border-zinc-100 py-1.5 text-right font-medium tabular-nums">
                {renderExpenseAmount(data.total, data.totalCurrency)}
              </td>
              <td className="border-b border-zinc-100 py-1.5 pl-4 text-right tabular-nums text-zinc-500">
                100%
              </td>
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  )
}

/** Group by key — stable insertion order via Map; items within each group keep their backend ordering. */
const groupIndicatorsByKey = (
  items: IndicatorValueItem[]
): Array<{ key: string | null; rows: IndicatorValueItem[] }> => {
  const map = new Map<string | null, IndicatorValueItem[]>()
  for (const item of items) {
    const k = item.group?.trim() ? item.group : null
    const arr = map.get(k)
    if (arr) {
      arr.push(item)
    } else {
      map.set(k, [item])
    }
  }
  return Array.from(map.entries(), ([key, rows]) => ({ key, rows }))
}

const renderIndicatorValuesContent = (items: IndicatorValueItem[]): ReactNode => {
  const hasAnyGroup = items.some((x) => x.group != null && String(x.group).trim() !== '')
  if (!hasAnyGroup) {
    return (
      <div className="flex flex-wrap gap-x-5 gap-y-1">
        {items.map((item, i) => (
          <span key={`${i}-${item.indicator}`}>
            <span className="text-zinc-500">{formatIndicatorLabel(item.indicator)}</span>
            <span className="ml-2 text-zinc-700 tabular-nums">{indicatorValueToText(item)}</span>
          </span>
        ))}
      </div>
    )
  }
  const sections = groupIndicatorsByKey(items)
  return (
    <div className="space-y-4">
      {sections.map((sec, si) => (
        <div key={`${String(sec.key)}-${si}`}>
          {sec.key ? (
            <div className="text-[11px] font-medium text-zinc-500 select-none mb-1.5">
              {indicatorGroupHeading(sec.key).replace(/^./, (c) => c.toUpperCase())}
            </div>
          ) : null}
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-[13px] leading-relaxed">
            {sec.rows.map((item, ri) => (
              <span key={`${si}-${ri}-${item.indicator}`}>
                <span className="text-zinc-500">{formatIndicatorLabel(item.indicator)}</span>
                <span className="ml-2 text-zinc-700 tabular-nums">
                  {indicatorValueToText(item)}
                </span>
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

const toSourceLabel = (value: string): string => {
  if (!value) {
    return value
  }
  try {
    const url = new URL(value.startsWith('http') ? value : `https://${value}`)
    return url.hostname.replace('www.', '')
  } catch {
    return value
  }
}

const toSourceHref = (value: string): string | undefined => {
  if (!value) {
    return undefined
  }
  if (value.startsWith('http://') || value.startsWith('https://')) {
    return value
  }
  if (value.includes('.') && !value.includes(' ')) {
    return `https://${value}`
  }
  return undefined
}

// ── Tool-specific metadata → display data extraction (presentation layer) ──
type ToolDisplayData = {
  indicatorValues: IndicatorValueItem[]
  tickerValues: TickerValueItem[]
  reasoning: string | null
}

type BookkeepingMatchItem = {
  description: string
  amount: string
  currency: string
  date: string
  sourceAccount?: string | null
  categoryPath?: string | null
}

const asRecord = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null

const toBookkeepingMatchItems = (value: unknown): BookkeepingMatchItem[] => {
  if (!Array.isArray(value)) {
    return []
  }
  return value
    .map((item): BookkeepingMatchItem | null => {
      const record = asRecord(item)
      if (!record) {
        return null
      }
      const description = typeof record.description === 'string' ? record.description.trim() : ''
      const amount = typeof record.amount === 'string' ? record.amount.trim() : ''
      const currency = typeof record.currency === 'string' ? record.currency.trim() : ''
      const date = typeof record.date === 'string' ? record.date.trim() : ''
      if (!description && !amount && !currency && !date) {
        return null
      }
      return {
        description,
        amount,
        currency,
        date,
        sourceAccount:
          typeof record.source_account === 'string' ? record.source_account.trim() : null,
        categoryPath: typeof record.category_path === 'string' ? record.category_path.trim() : null,
      } satisfies BookkeepingMatchItem
    })
    .filter((item): item is BookkeepingMatchItem => item !== null)
}

const extractToolDisplayData = (toolName: string | null, meta: MetadataValue): ToolDisplayData => {
  const out: ToolDisplayData = { indicatorValues: [], tickerValues: [], reasoning: null }
  if (!toolName) return out
  const prefix = toolName.split('.').pop() ?? toolName

  const pushNum = (
    obj: Record<string, unknown>,
    key: string,
    label: string,
    fmt: (v: number) => string
  ) => {
    const v = obj[key]
    if (typeof v === 'number' && Number.isFinite(v)) {
      out.indicatorValues.push({ indicator: label, value: fmt(v) })
    }
  }

  const fmtCur = (currency: string) => (v: number) =>
    `${currency} ${formatNumber(v, { maximumFractionDigits: 0 })}`
  const fmtRunwayMo = (v: number) =>
    v >= 9999 ? 'not depleting' : `${formatNumber(v, { maximumFractionDigits: 1 })} months`

  // ── quant_get_balance ──
  if (prefix === 'quant_get_balance') {
    const b = asRecord(meta.balance)
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : 'HKD'
      const f = fmtCur(cur)
      pushNum(b, 'net_worth', 'Net Worth', f)
      pushNum(b, 'liquid_assets', 'Liquid Assets', f)
      pushNum(b, 'total_assets', 'Total Assets', f)
      pushNum(b, 'total_liabilities', 'Liabilities', f)
    }
  }

  // ── quant_get_income ──
  if (prefix === 'quant_get_income') {
    const b = asRecord(meta.income_breakdown)
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : 'HKD'
      const period = typeof b.period === 'string' ? b.period : ''
      const f = fmtCur(cur)
      pushNum(b, 'total_income', `Total Income${period ? ` (${period})` : ''}`, f)
      const sources = Array.isArray(b.sources) ? b.sources : []
      for (const src of sources.slice(0, 5)) {
        const s = asRecord(src)
        if (s && typeof s.name === 'string' && typeof s.amount === 'number') {
          out.indicatorValues.push({ indicator: s.name, value: f(s.amount) })
        }
      }
    }
  }

  // ── quant_get_expenses ──
  if (prefix === 'quant_get_expenses') {
    const b = asRecord(meta.expense_breakdown)
    if (b) {
      const cur = typeof b.currency === 'string' && b.currency.trim() ? b.currency.trim() : null
      const period = typeof b.period === 'string' ? b.period : ''
      const expenseMetadata = {
        ...(period ? { period } : {}),
        ...(typeof b.start_date === 'string' ? { period_start_date: b.start_date } : {}),
        ...(typeof b.end_date === 'string' ? { period_end_date: b.end_date } : {}),
      }
      const totalValue = b.total_expense
      if (typeof totalValue === 'number' && Number.isFinite(totalValue)) {
        out.indicatorValues.push({
          indicator: `Total Expense${period ? ` (${period})` : ''}`,
          value: totalValue,
          currency: cur,
          group: 'expense_total',
          metadata: expenseMetadata,
        })
      }
      const cats = Array.isArray(b.categories) ? b.categories : []
      for (const cat of cats.slice(0, 5)) {
        const c = asRecord(cat)
        if (c && typeof c.name === 'string' && typeof c.amount === 'number') {
          out.indicatorValues.push({
            indicator: c.name,
            value: c.amount,
            currency: cur,
            group: 'expense_category',
            metadata: expenseMetadata,
          })
          if (typeof c.percentage === 'number' && Number.isFinite(c.percentage)) {
            out.indicatorValues.push({
              indicator: `Expense Share: ${c.name}`,
              value: c.percentage,
              group: 'expense_share',
              metadata: expenseMetadata,
            })
          }
        }
      }
    }
  }

  // ── quant_get_cashflow ──
  if (prefix === 'quant_get_cashflow') {
    const cf = Array.isArray(meta.cash_flow) ? meta.cash_flow : []
    for (const item of (cf as unknown[]).slice(-3)) {
      const e = asRecord(item)
      if (e) {
        const p = typeof e.period === 'string' ? e.period.slice(0, 7) : ''
        const net = e.net
        if (p && typeof net === 'number' && Number.isFinite(net)) {
          out.indicatorValues.push({
            indicator: p,
            value: `Net ${formatNumber(net, { maximumFractionDigits: 0 })}`,
          })
        }
      }
    }
  }

  // ── quant_deep_scan — summary metrics + health status ──
  if (prefix === 'quant_deep_scan') {
    // `summary` is a lightweight extract that survives _HEAVY_KEYS stripping
    const s = asRecord(meta.summary)
    if (s) {
      const f = fmtCur('HKD')
      pushNum(s, 'net_worth', 'Net Worth', f)
      pushNum(s, 'total_assets', 'Total Assets', f)
      pushNum(s, 'total_liabilities', 'Liabilities', f)
      pushNum(s, 'avg_burn', 'Avg Burn', f)
      if (typeof s.volatility === 'string') {
        out.indicatorValues.push({ indicator: 'Volatility', value: s.volatility })
      }
      const emergencyMonths =
        typeof s.zero_income_emergency_coverage_months === 'number'
          ? s.zero_income_emergency_coverage_months
          : null
      if (emergencyMonths != null && Number.isFinite(emergencyMonths)) {
        out.indicatorValues.push({
          indicator: 'Zero-Income Coverage',
          value: `${formatNumber(emergencyMonths, { maximumFractionDigits: 1 })} months`,
        })
      }
      const runwayMonths =
        typeof s.net_burn_runway_months === 'number' ? s.net_burn_runway_months : s.runway_months
      const mo = typeof runwayMonths === 'number' ? runwayMonths : null
      if (mo != null && Number.isFinite(mo)) {
        out.indicatorValues.push({
          indicator: 'Net-Burn Runway',
          value:
            mo >= 9999
              ? 'not depleting'
              : `${formatNumber(mo, { maximumFractionDigits: 0 })} months`,
        })
      }
      const runwayStatus =
        typeof s.net_burn_runway_status === 'string' ? s.net_burn_runway_status : s.runway_status
      if (typeof runwayStatus === 'string') {
        out.indicatorValues.push({ indicator: 'Net-Burn Status', value: runwayStatus })
      }
      if (typeof s.savings_rate === 'number' && Number.isFinite(s.savings_rate as number)) {
        out.indicatorValues.push({
          indicator: 'Savings Rate',
          value: `${formatNumber(s.savings_rate as number, { maximumFractionDigits: 1 })}%`,
        })
      }
      pushNum(s, 'shock_net', 'Shock Net', f)
      if (typeof s.recovery_months === 'number' && (s.recovery_months as number) > 0) {
        out.indicatorValues.push({
          indicator: 'Recovery',
          value: `${s.recovery_months} months`,
        })
      }
    }
    const h = asRecord(meta.health)
    if (h && typeof h.status === 'string') {
      out.reasoning = `Health: ${h.status}`
    }
  }

  // ── quant_get_accounts — category list ──
  if (prefix === 'quant_get_accounts') {
    const categories = Array.isArray(meta.categories) ? (meta.categories as string[]) : []
    const count = typeof meta.count === 'number' ? meta.count : categories.length
    if (count > 0) {
      out.indicatorValues.push({ indicator: 'Categories', value: String(count) })
    }
    if (categories.length > 0) {
      out.reasoning =
        categories.slice(0, 8).join(' · ') +
        (categories.length > 8 ? ` +${categories.length - 8}` : '')
    }
  }

  // ── quant_simulate_spending — health status ──
  if (prefix === 'quant_simulate_spending') {
    const h = asRecord(meta.health)
    if (h && typeof h.status === 'string') {
      out.reasoning = `Health: ${h.status}`
    }
    const report = asRecord(meta.report)
    const sim = asRecord(meta.simulation) ?? asRecord(report?.simulation)
    if (sim) {
      pushNum(
        sim,
        'emergency_coverage_post_months',
        'Zero-Income Coverage After Spend',
        fmtRunwayMo
      )
      pushNum(sim, 'net_burn_runway_post_months', 'Net-Burn Runway After Spend', fmtRunwayMo)
      pushNum(sim, 'recovery_months_to_restore_spend', 'Recovery To Restore Spend', fmtRunwayMo)
    }
  }

  // ── cashflow_project_runway ──
  if (prefix === 'cashflow_project_runway') {
    pushNum(meta, 'base_scenario_months', 'Income-Stable Runway', fmtRunwayMo)
    const bp = meta.bankruptcy_probability
    if (typeof bp === 'number' && Number.isFinite(bp)) {
      out.indicatorValues.push({
        indicator: 'Bankruptcy Prob',
        value: formatPercentValue(bp * 100),
      })
    }
  }

  // ── market_fx_rates ──
  if (prefix === 'market_fx_rates') {
    const r = asRecord(meta.rates)
    if (r) {
      for (const pair of Object.keys(r).sort().slice(0, 6)) {
        const rate = r[pair]
        if (typeof rate === 'number' && Number.isFinite(rate)) {
          out.indicatorValues.push({
            indicator: pair,
            value: formatNumber(rate, { maximumFractionDigits: 4 }),
          })
        }
      }
    }
  }

  // ── market_macro_indicators ──
  if (prefix === 'market_macro_indicators') {
    const fmtPct = (v: number) => formatPercentValue(v * 100)
    pushNum(meta, 'gdp_growth', 'GDP Growth', fmtPct)
    pushNum(meta, 'inflation_rate', 'Inflation', fmtPct)
    pushNum(meta, 'risk_free_rate', 'Risk-Free Rate', fmtPct)
    const fxr = asRecord(meta.fx_rates)
    if (fxr) {
      for (const pair of Object.keys(fxr).sort().slice(0, 4)) {
        const rate = fxr[pair]
        if (typeof rate === 'number' && Number.isFinite(rate)) {
          out.indicatorValues.push({
            indicator: pair,
            value: formatNumber(rate, { maximumFractionDigits: 4 }),
          })
        }
      }
    }
  }

  // ── Scout tools + market_snapshot: extracted_price + market_data → ticker_values ──
  if (prefix === 'market_snapshot' || prefix.startsWith('scout_')) {
    // extracted_price → single indicator
    const ep = meta.extracted_price
    if (typeof ep === 'number' && Number.isFinite(ep)) {
      out.indicatorValues.push({
        indicator: 'Extracted Price',
        value: `HKD ${formatNumber(ep, { maximumFractionDigits: 0 })}`,
      })
    }
    // price_breakdown → indicators
    const pb = asRecord(meta.price_breakdown)
    if (pb) {
      for (const [label, amount] of Object.entries(pb)) {
        if (typeof amount === 'number' && Number.isFinite(amount)) {
          out.indicatorValues.push({
            indicator: label,
            value: `HKD ${formatNumber(amount, { maximumFractionDigits: 0 })}`,
          })
        }
      }
    }
    // market_data: {ticker: {price, currency, change_percent, source}} → tickerValues
    const md = asRecord(meta.market_data)
    if (md) {
      for (const ticker of Object.keys(md).slice(0, 10)) {
        const entry = asRecord(md[ticker])
        if (!entry) continue
        const price = typeof entry.price === 'number' ? entry.price : null
        const currency = typeof entry.currency === 'string' ? entry.currency : null
        const changePercent = typeof entry.change_percent === 'number' ? entry.change_percent : null
        const source = typeof entry.source === 'string' ? entry.source : null
        if (price != null) {
          out.tickerValues.push({ ticker, price, currency, change_percent: changePercent, source })
        }
      }
    }
  }

  return out
}

/** Matches tool-step header first column so verb + tool slug lines up with meta `Data` / body column. */
const META_ROW_GAP_CLASS = 'gap-3'
const META_LABEL_COL_CLASS = 'w-14 shrink-0'

/** Fade in/out for timeline rows — matches expand/collapse easing in this file */
const THINKING_TIMELINE_EASE = [0.23, 1, 0.32, 1] as const
const THINKING_TIMELINE_FADE_SEC = 0.2

/** Bounded height for motion (avoid `height: 'auto'` — repeated layout thrash when collapsing). */
const TOOL_METADATA_PANEL_MAX_HEIGHT_PX = 560

const COLLAPSE_TRANSITION_SEC = 0.18

/** Keep one tool row mounted across running → completed label changes for the same invocation. */
const toolTimelineKey = (step: LogChunk, index: number): string => {
  const meta = (step.metadata ?? {}) as Record<string, unknown>
  const callId = typeof meta.call_id === 'string' ? meta.call_id : null
  const tool = typeof meta.tool === 'string' ? meta.tool : ''
  const base = callId ?? `i${index}`
  return `${base}::${tool}`
}

const renderMetaRow = (label: string, content: ReactNode) => (
  <div className={`flex items-start ${META_ROW_GAP_CLASS} leading-relaxed`}>
    <span
      className={`${META_LABEL_COL_CLASS} text-[11px] font-medium text-zinc-500 select-none py-0.5`}
    >
      {label}
    </span>
    <div className="min-w-0 flex-1 text-[13px] text-zinc-700 font-sans">{content}</div>
  </div>
)

type InterleavedSegment = { kind: 'tool'; step: LogChunk }

/** Verb shown when a tool finishes; wire format stays `Completed <tool>` for logs/API. */
const TOOL_FINISHED_VERB = 'Executed'

/** Success verb for tools whose capability contract is `skill`. */
const RUNTIME_SKILL_SUCCESS_VERB = 'Learned'

const toInProgressAction = (action: string): string => {
  if (/^(Failed|Question cancelled|Denied|Rejected|Expired)\b/.test(action)) {
    return action
  }

  const exact: Record<string, string> = {
    'Analysis complete': 'Analyzing',
    'Tool collection complete': 'Collecting tools',
    'Tool execution complete': 'Executing tools',
    'Response ready': 'Preparing response',
    'Streaming synthesis complete': 'Synthesizing response',
  }
  if (exact[action]) {
    return exact[action]
  }

  const replacements: [RegExp, string][] = [
    [/^Asked\s+/, 'Asking '],
    [/^Matched\s+/, 'Matching '],
    [/^Loaded\s+/, 'Loading '],
    [/^Learned\s+/, 'Learning '],
    [/^Read\s+/, 'Reading '],
    [/^Searched\s+/, 'Searching '],
    [/^Ran\s+/, 'Running '],
    [/^Completed\s+/, 'Executing '],
    [/^Executed\s+/, 'Executing '],
    [/^Found\s+/, 'Finding '],
    [/^Planned\s+/, 'Planning '],
    [/^Prepared\s+/, 'Preparing '],
    [/^Approved\s+/, 'Approving '],
  ]
  const [pattern, replacement] = replacements.find(([pattern]) => pattern.test(action)) ?? []
  const inProgress = pattern && replacement ? action.replace(pattern, replacement) : action
  return inProgress.replace(/,\s+read\s+/i, ', reading ')
}

const renderStatusText = (text: string, isActive: boolean, className: string) => {
  if (!isActive) {
    return <span className={className}>{text}</span>
  }

  return (
    <Shimmer as="span" className={className} textSwapOnChange={false}>
      {text}
    </Shimmer>
  )
}

/** Strip leading `{verb} ` from API labels so the verb column is not duplicated in the detail tail. */
function stripStructuredVerbPrefix(label: string, verb: string): string {
  const escaped = verb.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return label.replace(new RegExp(`^${escaped}\\s+`, 'i'), '').trim()
}

/** Backend success labels often use `Completed …` while the header verb column says Executed — strip both. */
function stripFinishedCompletionPrefixes(label: string): string {
  let s = label.trim()
  let prev = ''
  while (s !== prev) {
    prev = s
    s = stripStructuredVerbPrefix(s, TOOL_FINISHED_VERB)
    s = stripStructuredVerbPrefix(s, 'Completed')
  }
  return s.trim()
}

/** Align `quant_deep_scan` with display name `Quant Deep Scan` for redundancy checks. */
function looseToolIdentityKey(s: string): string {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .replace(/_+/g, '_')
}

const USER_HIDDEN_RUNTIME_SKILL_KEYS = new Set(['fact_citation', 'fact_citation_ref_markers'])

function isUserHiddenRuntimeSkillName(value: string | null | undefined): boolean {
  if (!value) return false
  return USER_HIDDEN_RUNTIME_SKILL_KEYS.has(looseToolIdentityKey(value))
}

function isUserHiddenRuntimeSkillStep(step: LogChunk): boolean {
  const meta = (step.metadata ?? {}) as Record<string, unknown>
  const display = toToolDisplayMetadata(meta.display)
  return display?.hidden === true
}

/**
 * Default `ToolFactConfig.summary` strings (vestry/orchestrator/tools.py) — shown as `display.label`
 * on success; hide as a third column when the middle column already names the tool.
 */
const TOOL_DEFAULT_SUMMARY_LABELS = new Set(
  [
    'Analyzing financials',
    'Checking balance',
    'Expense breakdown',
    'Income breakdown',
    'Cash flow analysis',
    'Spending simulation',
    'Drawdown analysis',
    'Account schema',
    'Formula evaluation',
    'Live market snapshot',
    'FX rates',
    'Macro indicators',
    'Historical return data',
    'Runway projection',
    'Life event simulation',
    'Bankruptcy Monte Carlo',
    'Portfolio risk metrics',
    'Allocation optimization',
    'Stress test',
    'Portfolio drawdown analysis',
    'Debt quality score',
    'Prepay vs invest comparison',
    'Anomaly detection',
    'Burn rate statistics',
    'Researching destination costs',
    'Building travel budget',
    'Comparing travel scenarios',
    'Calculating travel recovery plan',
    'Fetch persisted tool result',
    'Tool search',
    'Ask user question',
    'Learning skill',
  ].map((x) => x.toLowerCase())
)

function structuredLabelRemainder(
  label: string,
  verb: string,
  state: ToolDisplayMetadata['state']
): string {
  if (state === 'success') {
    return stripFinishedCompletionPrefixes(stripStructuredVerbPrefix(label, verb))
  }
  return stripStructuredVerbPrefix(label, verb)
}

const renderStepAction = (action: string) => {
  const patterns: [RegExp, (m: RegExpMatchArray) => React.ReactNode][] = [
    [
      /^Completed\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-700 font-normal">{TOOL_FINISHED_VERB}</span>{' '}
          <span className="font-mono text-[12px] text-zinc-500 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Calling\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Calling</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Asking question$/,
      () => (
        <>
          <span className="text-zinc-400 font-normal">Asking</span>{' '}
          <span className="text-zinc-700">question</span>
        </>
      ),
    ],
    [
      /^Asked\s+(\d+)\s+questions?$/,
      (m) => (
        <>
          <span className="text-zinc-700 font-normal">Asked</span>{' '}
          <span className="text-zinc-700">{m[1]}</span>{' '}
          <span className="text-zinc-500">{m[1] === '1' ? 'question' : 'questions'}</span>
        </>
      ),
    ],
    [
      /^Starting\s+agentic research\s*\((.+)\)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Starting</span>{' '}
          <span className="text-zinc-700">agentic research</span>{' '}
          <span className="text-zinc-400 text-[11px]">({m[1]})</span>
        </>
      ),
    ],
    [
      /^Starting\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Starting</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Planned\s+(\d+)\s+(?:data\s+)?tools?:\s*(.*)$/,
      (m) => {
        const tools =
          m[2] && m[2] !== 'none'
            ? m[2]
                .split(',')
                .map((t) => t.trim())
                .filter(Boolean)
            : []
        return (
          <>
            <span className="text-zinc-400 font-normal">Planned</span>{' '}
            <span className="text-zinc-700">{m[1]}</span>{' '}
            <span className="text-zinc-500">tools</span>
            {tools.length > 0 && (
              <>
                {' '}
                <span className="font-mono text-[11px] text-zinc-500 tracking-tight">
                  {tools.join(' · ')}
                </span>
              </>
            )}
          </>
        )
      },
    ],
    [
      /^Failed\s+([^:]+):\s*(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Failed</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>{' '}
          <span className="text-zinc-400 text-[11px] truncate max-w-[200px]">{m[2]}</span>
        </>
      ),
    ],
    [
      /^Loaded\s+(\d+)\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Loaded</span>{' '}
          <span className="text-zinc-700">{m[1]}</span>{' '}
          <span className="text-zinc-500">{m[2]}</span>
        </>
      ),
    ],
    [
      /^Turn\s+(\d+):\s*(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Turn {m[1]}</span>{' '}
          <span className="text-zinc-500">{m[2]}</span>
        </>
      ),
    ],
    [
      /^Found\s+(\d+)\s+results\s+from\s+(\d+)\s+sources$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Found</span>{' '}
          <span className="text-zinc-700">{m[1]}</span>{' '}
          <span className="text-zinc-500">results from</span>{' '}
          <span className="text-zinc-700">{m[2]}</span>{' '}
          <span className="text-zinc-500">sources</span>
        </>
      ),
    ],
    [
      /^Found\s+(\d+)\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Found</span>{' '}
          <span className="text-zinc-700">{m[1]}</span>{' '}
          <span className="text-zinc-500">{m[2]}</span>
        </>
      ),
    ],
    [
      /^Fetched\s+(\d+)\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Fetched</span>{' '}
          <span className="text-zinc-700">{m[1]}</span>{' '}
          <span className="text-zinc-500">{m[2]}</span>
        </>
      ),
    ],
    [
      /^Fetching\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Fetching</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Searching:\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Searching</span>{' '}
          <span className="text-zinc-500 truncate max-w-[300px]">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Searching X\/Twitter:\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Searching</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">X</span>{' '}
          <span className="text-zinc-500 truncate max-w-[300px]">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Searching\s+(web \+ X|the web|X\/Twitter)$/,
      (m) => {
        const d = m[1] === 'X/Twitter' ? 'X' : m[1]
        return (
          <>
            <span className="text-zinc-400 font-normal">Searching</span>{' '}
            <span className="text-zinc-500">{d}</span>
          </>
        )
      },
    ],
    [
      /^Querying\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Querying</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Synthesizing\s+response\s+via\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Synthesizing via</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Synthesizing\s+(\d+)\s+sources$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Synthesizing</span>{' '}
          <span className="text-zinc-700">{m[1]}</span>{' '}
          <span className="text-zinc-500">sources</span>
        </>
      ),
    ],
    [
      /^Synthesizing\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Synthesizing</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Generating\s+(.+)\s+response$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Generating</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Running\s+stress test:\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Running</span>{' '}
          <span className="text-zinc-500">stress test</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Running\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Running</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Connecting to\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Connecting to</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Analyzing\s+historical drawdown:\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Analyzing</span>{' '}
          <span className="text-zinc-500">historical drawdown</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Analyzing\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Analyzing</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^(.+)\s+synthesis\s+complete$/i,
      (m) => (
        <>
          <span className="text-zinc-500">{m[1]} synthesis</span>{' '}
          <span className="text-zinc-400 font-normal">complete</span>
        </>
      ),
    ],
    [
      /^(.+)\s+complete:\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-500">{m[1]}</span>{' '}
          <span className="text-zinc-400 font-normal">complete</span>{' '}
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[2]}</span>
        </>
      ),
    ],
    [
      /^(.+)\s+failed,\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-500">{m[1]}</span>{' '}
          <span className="text-zinc-400 font-normal">failed</span>{' '}
          <span className="text-zinc-400 text-[11px]">{m[2]}</span>
        </>
      ),
    ],
    [
      /^(.+)\s+fallback$/i,
      (m) => (
        <>
          <span className="text-zinc-500">{m[1]}</span>{' '}
          <span className="text-zinc-400 font-normal">fallback</span>
        </>
      ),
    ],
    [
      /^Simulating\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Simulating</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Projecting\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Projecting</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Retrieving\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Retrieving</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Planning\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Planning</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^Streaming\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-400 font-normal">Streaming</span>{' '}
          <span className="text-zinc-500">{m[1]}</span>
        </>
      ),
    ],
    [
      /^(.+)\s+-\s+(.+)$/,
      (m) => (
        <>
          <span className="text-zinc-500">{m[1]}</span> <span className="text-zinc-300">—</span>{' '}
          <span className="text-zinc-400">{m[2]}</span>
        </>
      ),
    ],
  ]

  const statics: Record<string, React.ReactNode> = {
    'Analysis complete': (
      <>
        <span className="text-zinc-500">Analysis</span>{' '}
        <span className="text-zinc-400 font-normal">complete</span>
      </>
    ),
    'Tool collection complete': (
      <>
        <span className="text-zinc-500">Tool collection</span>{' '}
        <span className="text-zinc-400 font-normal">complete</span>
      </>
    ),
    'Tool execution complete': (
      <>
        <span className="text-zinc-500">Tool execution</span>{' '}
        <span className="text-zinc-400 font-normal">complete</span>
      </>
    ),
    'Response ready': (
      <>
        <span className="text-zinc-500">Response</span>{' '}
        <span className="text-zinc-400 font-normal">ready</span>
      </>
    ),
    'Streaming synthesis complete': (
      <>
        <span className="text-zinc-500">Streaming synthesis</span>{' '}
        <span className="text-zinc-400 font-normal">complete</span>
      </>
    ),
    'Starting analysis pipeline': (
      <>
        <span className="text-zinc-400 font-normal">Starting</span>{' '}
        <span className="text-zinc-700">analysis pipeline</span>
      </>
    ),
    'Starting full intelligence gathering': (
      <>
        <span className="text-zinc-400 font-normal">Starting</span>{' '}
        <span className="text-zinc-700">full intelligence gathering</span>
      </>
    ),
  }

  if (statics[action])
    return <span className="inline-flex items-baseline gap-1 flex-wrap">{statics[action]}</span>
  for (const [re, render] of patterns) {
    const m = action.match(re)
    if (m) return <span className="inline-flex items-baseline gap-1 flex-wrap">{render(m)}</span>
  }
  return <span>{action}</span>
}

/** Two-column layout aligned with `renderMetaRow`: verb in label column, tool slug in content column. */
const renderAlignedToolHeaderAction = (
  action: string,
  chevron: ReactNode | null,
  isActive = false
) => {
  const completed = action.match(/^Completed\s+(.+)$/)
  if (completed) {
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        <span className={`${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-700 py-0.5`}>
          {TOOL_FINISHED_VERB}
        </span>
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          <span className="font-mono text-[12px] text-zinc-500 tracking-tight">{completed[1]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const calling = action.match(/^Calling\s+(.+)$/)
  if (calling) {
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        {renderStatusText(
          'Calling',
          isActive,
          `${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`
        )}{' '}
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{calling[1]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const executing = action.match(/^Executing\s+(.+)$/)
  if (executing) {
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        {renderStatusText(
          'Executing',
          isActive,
          `${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`
        )}{' '}
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{executing[1]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const askingQuestion = action.match(/^Asking(?:\s+(\d+))?\s+questions?$/)
  if (askingQuestion) {
    const count = askingQuestion[1] ?? null
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        {renderStatusText(
          'Asking',
          isActive,
          `${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`
        )}{' '}
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          {count ? <span>{count}</span> : null}
          {count ? ' ' : null}
          <span className={count ? 'text-zinc-500' : undefined}>
            {count === '1' || count == null ? 'question' : 'questions'}
          </span>
          {chevron}
        </span>
      </div>
    )
  }
  const askedQuestion = action.match(/^Asked\s+(\d+)\s+questions?$/)
  if (askedQuestion) {
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        <span className={`${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-700 py-0.5`}>
          Asked
        </span>{' '}
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          <span>{askedQuestion[1]}</span>{' '}
          <span className="text-zinc-500">
            {askedQuestion[1] === '1' ? 'question' : 'questions'}
          </span>
          {chevron}
        </span>
      </div>
    )
  }
  const matchedSkills = action.match(/^(Matching|Matched)\s+(\d+)\s+skills?$/)
  if (matchedSkills) {
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        {renderStatusText(
          matchedSkills[1],
          isActive,
          `${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`
        )}{' '}
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          <span>{matchedSkills[2]}</span>{' '}
          <span className="text-zinc-500">{matchedSkills[2] === '1' ? 'skill' : 'skills'}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const failed = action.match(/^Failed\s+([^:]+):\s*(.+)$/)
  if (failed) {
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        <span className={`${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`}>
          Failed
        </span>
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{failed[1]}</span>
          <span className="text-zinc-400 text-[11px] truncate max-w-[200px]">{failed[2]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  if (isActive) {
    const [verb, ...detailParts] = action.split(/\s+/)
    const detail = detailParts.join(' ')
    return (
      <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
        {renderStatusText(
          verb,
          true,
          `${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`
        )}{' '}
        <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
          {detail}
          {chevron}
        </span>
      </div>
    )
  }
  return (
    <span className="flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
      {renderStepAction(action)}
      {chevron}
    </span>
  )
}

const structuredToolVerb = (display: ToolDisplayMetadata, isActive = false): string => {
  if (isActive || display.state === 'running') {
    switch (display.capability_kind) {
      case 'skill':
        return 'Learning'
      case 'read':
        return 'Reading'
      case 'search':
        return 'Searching'
      case 'command':
      case 'action':
        return 'Running'
      case 'analysis':
        return 'Loading'
      case 'legacy_unknown':
        return 'Calling'
    }
  }
  if (display.state === 'success') {
    switch (display.capability_kind) {
      case 'skill':
        return RUNTIME_SKILL_SUCCESS_VERB
      case 'read':
        return 'Read'
      case 'search':
        return 'Searched'
      case 'command':
        return 'Ran'
      case 'analysis':
        return 'Loaded'
      case 'action':
        return 'Completed'
      case 'legacy_unknown':
        return TOOL_FINISHED_VERB
    }
  }
  if (display.state === 'error') return 'Failed'
  if (display.state === 'pending' || display.state === 'ask') return 'Approval'
  if (display.state === 'allow') return 'Approved'
  if (display.state === 'deny') return 'Denied'
  if (display.state === 'passthrough') return 'Bypassed'
  const unreachableState: never = display.state
  return unreachableState
}

const renderStructuredToolHeaderAction = (
  display: ToolDisplayMetadata,
  chevron: ReactNode | null,
  action: string,
  isActive = false
) => {
  if (display.interaction_kind === 'question') {
    return renderAlignedToolHeaderAction(action, chevron, isActive)
  }

  const label = display.label?.trim() || null
  const name = display.user_facing_name

  if (display.transparent_wrapper && label) {
    return (
      <span className="flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
        {renderStatusText(label, isActive, '')}
        {chevron}
      </span>
    )
  }

  const verb = structuredToolVerb(display, isActive)

  let detail: string | null = null
  if (display.capability_kind === 'skill' && display.state === 'success') {
    detail = null
  } else if (label && verb) {
    const remainder = structuredLabelRemainder(label, verb, display.state)
    const sameAsName =
      remainder === name || looseToolIdentityKey(remainder) === looseToolIdentityKey(name)
    const genericDefaultSummary =
      display.state === 'success' && TOOL_DEFAULT_SUMMARY_LABELS.has(remainder.toLowerCase())
    if (remainder && !sameAsName && !genericDefaultSummary) {
      detail = remainder
    }
  }

  return (
    <div className={`flex items-baseline ${META_ROW_GAP_CLASS} min-w-0`}>
      {renderStatusText(
        verb,
        isActive,
        `${META_LABEL_COL_CLASS} text-[13px] font-normal text-zinc-400 py-0.5`
      )}{' '}
      <span className="min-w-0 flex-1 flex items-baseline gap-1.5 text-[13px] text-zinc-700 leading-relaxed">
        <span className="font-mono text-[12px] text-zinc-700 tracking-tight">{name}</span>
        {detail ? (
          <span className="text-zinc-400 text-[11px] truncate max-w-[240px]">{detail}</span>
        ) : null}
        {chevron}
      </span>
    </div>
  )
}

/** Shared tool row used by both the legacy Thinking block and the ordered run timeline. */
export const ToolActivityRow = ({
  step,
  isActive = false,
}: { step: LogChunk; isActive?: boolean }) => {
  const [isExpanded, setIsExpanded] = useState(false)
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()

  const metadata = (step.metadata ?? {}) as MetadataValue
  const metadataKeys = Object.keys(metadata).sort()
  const display = toToolDisplayMetadata(metadata.display)
  const shouldShimmer =
    isActive &&
    display?.state !== 'error' &&
    !/^(Failed|Question cancelled|Denied|Rejected|Expired)\b/.test(step.action)
  const displayAction = shouldShimmer ? toInProgressAction(step.action) : step.action
  const toolDisplay = extractToolDisplayData(toStringValue(metadata.tool), metadata)
  const provider = toStringValue(metadata.provider)
  const sources = uniqueStrings(toStringArray(metadata.sources))
  const sourceUrls = uniqueStrings(toStringArray(metadata.source_urls))
  const sourcesTotal = toNumberValue(metadata.sources_total) || 0
  const sourceUrlsTotal = toNumberValue(metadata.source_urls_total) || 0
  const tickers = uniqueStrings(toStringArray(metadata.tickers))
  const indicators = uniqueStrings(toStringArray(metadata.indicators))
  const matchedSkills = uniqueStrings(
    toStringArray(metadata.skills).filter((skillId) => !isUserHiddenRuntimeSkillName(skillId))
  )
  const directTickers = toTickerValues(metadata.ticker_values)
  const tickerValues = directTickers.length > 0 ? directTickers : toolDisplay.tickerValues
  const directIndicators = toIndicatorValues(metadata.indicator_values)
  const indicatorValues =
    directIndicators.length > 0 ? directIndicators : toolDisplay.indicatorValues
  const expenseTableData = expenseTableDataFromIndicators(indicatorValues)
  const askedQuestionItems = toAskedQuestionDisplayItems(metadata.arguments)
  const durationMs = toNumberValue(metadata.duration_ms)
  const reasoning = toStringValue(metadata.reasoning) ?? toolDisplay.reasoning
  const artifactRef = display?.artifact_ref ?? null
  const bookkeepingMatches = toBookkeepingMatchItems(metadata.bookkeeping_recent_matches)
  const bookkeepingConfidence = toStringValue(metadata.bookkeeping_confidence)
  const bookkeepingMatchCount = toNumberValue(metadata.bookkeeping_match_count)
  const bookkeepingOverallScore = toNumberValue(metadata.bookkeeping_overall_score)
  const bookkeepingAccountScore = toNumberValue(metadata.bookkeeping_top_account_score)
  const bookkeepingCategoryScore = toNumberValue(metadata.bookkeeping_top_category_score)
  const bookkeepingAccountConfidence = toStringValue(metadata.bookkeeping_account_confidence)
  const bookkeepingCategoryConfidence = toStringValue(metadata.bookkeeping_category_confidence)
  const bookkeepingMatchStrategy = toStringValue(metadata.bookkeeping_match_strategy)
  const bookkeepingCandidateSource = toStringValue(metadata.bookkeeping_candidate_source)
  const bookkeepingMatchedTerms = uniqueStrings(toStringArray(metadata.bookkeeping_matched_terms))
  const bookkeepingBasis = formatMatchBasis(bookkeepingMatchStrategy, bookkeepingCandidateSource)
  const bookkeepingTopAccounts = Array.isArray(metadata.bookkeeping_top_accounts)
    ? metadata.bookkeeping_top_accounts
    : []
  const bookkeepingTopCategories = Array.isArray(metadata.bookkeeping_top_categories)
    ? metadata.bookkeeping_top_categories
    : []
  const shockProfile = toStringValue(metadata.shock_profile)
  const shockIncomeDropPct = toNumberValue(metadata.shock_income_drop_pct)
  const shockExpenseIncreasePct = toNumberValue(metadata.shock_expense_increase_pct)
  const shockIncomeDisplay =
    shockIncomeDropPct != null ? formatPercentValue(-shockIncomeDropPct * 100) : null
  const shockExpenseDisplay =
    shockExpenseIncreasePct != null ? formatPercentValue(shockExpenseIncreasePct * 100) : null
  const hasShockParams = Boolean(shockProfile || shockIncomeDisplay || shockExpenseDisplay)

  const headerMeta = [provider, durationMs ? formatDuration(durationMs) : null]
    .filter(Boolean)
    .join(' · ')

  const sourceItems =
    sourceUrls.length > 0
      ? sourceUrls.map((url: string) => ({ label: toSourceLabel(url), href: toSourceHref(url) }))
      : sources.map((s: string) => ({ label: s, href: undefined as string | undefined }))
  const foundSourcesMatch = step.action.match(/Found\s+\d+\s+results\s+from\s+(\d+)\s+sources/)
  const synthesizingMatch = step.action.match(/Synthesizing\s+(\d+)\s+sources/)
  const actionCount = foundSourcesMatch
    ? Number.parseInt(foundSourcesMatch[1], 10)
    : synthesizingMatch
      ? Number.parseInt(synthesizingMatch[1], 10)
      : 0
  const metadataTotal = Math.max(sourceUrlsTotal, sourcesTotal)
  const totalSourceCount = actionCount > 0 ? actionCount : metadataTotal
  const sourceOverflowCount =
    totalSourceCount > sourceItems.length ? totalSourceCount - sourceItems.length : 0

  const showTickers = tickers.length > 0 && tickerValues.length === 0
  const showIndicators = indicators.length > 0 && indicatorValues.length === 0
  const hasMetadata = Boolean(
    sourceItems.length ||
      matchedSkills.length ||
      showTickers ||
      showIndicators ||
      tickerValues.length ||
      indicatorValues.length ||
      artifactRef ||
      reasoning ||
      bookkeepingMatches.length > 0 ||
      bookkeepingTopAccounts.length > 0 ||
      bookkeepingTopCategories.length > 0 ||
      bookkeepingConfidence != null ||
      bookkeepingMatchCount != null ||
      bookkeepingOverallScore != null ||
      bookkeepingAccountConfidence != null ||
      bookkeepingCategoryConfidence != null ||
      bookkeepingBasis != null ||
      bookkeepingMatchedTerms.length > 0 ||
      askedQuestionItems.length > 0 ||
      hasShockParams
  )
  useEffect(() => {
    if (!step.action.startsWith('Completed ') && !step.action.startsWith('Generated ')) {
      return
    }
  }, [
    step.action,
    hasMetadata,
    metadataKeys,
    sourceItems.length,
    indicatorValues.length,
    tickerValues.length,
    artifactRef,
    reasoning,
    headerMeta,
    sourceItems,
    sources,
    sourceUrls,
  ])

  const chevronControl = (
    <motion.span
      aria-hidden="true"
      animate={{ rotate: isExpanded ? 90 : 0 }}
      transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
      className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity self-center"
    >
      <ChevronRightIcon className="h-3 w-3" strokeWidth={1.5} />
    </motion.span>
  )
  const header = display
    ? renderStructuredToolHeaderAction(display, chevronControl, displayAction, shouldShimmer)
    : renderAlignedToolHeaderAction(displayAction, chevronControl, shouldShimmer)
  const staticHeader = display
    ? renderStructuredToolHeaderAction(display, null, displayAction, shouldShimmer)
    : renderAlignedToolHeaderAction(displayAction, null, shouldShimmer)

  const metadataPanel = (
    <div className="mt-3 space-y-3">
      {sourceItems.length > 0 &&
        renderMetaRow(
          'Sources',
          <div className="flex flex-wrap gap-2 items-center">
            {sourceItems.map((item, i) =>
              item.href ? (
                <a
                  key={i}
                  href={item.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="bg-zinc-100 hover:bg-zinc-200 text-zinc-600 px-2 py-0.5 rounded text-[11px] transition-colors truncate max-w-[200px]"
                >
                  {item.label}
                </a>
              ) : (
                <span key={i} className="bg-zinc-100 text-zinc-600 px-2 py-0.5 rounded text-[11px]">
                  {item.label}
                </span>
              )
            )}
            {sourceOverflowCount > 0 && (
              <span className="text-zinc-400 text-[11px]">+{sourceOverflowCount}</span>
            )}
          </div>
        )}
      {matchedSkills.length > 0 &&
        renderMetaRow(
          'Skills',
          <div className="flex flex-wrap gap-2 items-center">
            {matchedSkills.map((skillId) => (
              <span
                key={skillId}
                className="bg-zinc-100 text-zinc-600 px-2 py-0.5 rounded text-[11px] font-mono tracking-tight"
              >
                {skillId}
              </span>
            ))}
          </div>
        )}
      {tickerValues.length > 0 &&
        renderMetaRow(
          'Prices',
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            {tickerValues.map((item, i) => (
              <span key={i}>
                <span className="text-zinc-500">{item.ticker}</span>
                <span className="ml-2 text-zinc-900">
                  {formatCurrencyValue(item.price ?? 0, item.currency)}
                </span>
                {item.change_percent != null && (
                  <span
                    className={`ml-1.5 text-[11px] ${item.change_percent >= 0 ? 'text-emerald-500/60' : 'text-rose-500/60'}`}
                  >
                    {formatPercentValue(item.change_percent)}
                  </span>
                )}
              </span>
            ))}
          </div>
        )}
      {showTickers && renderMetaRow('Tickers', tickers.join(', '))}
      {indicatorValues.length > 0 &&
        renderMetaRow(
          'Data',
          expenseTableData
            ? renderExpenseTable(expenseTableData)
            : renderIndicatorValuesContent(indicatorValues)
        )}
      {showIndicators && renderMetaRow('Data', indicators.map(formatIndicatorLabel).join(', '))}
      {askedQuestionItems.length > 0 &&
        renderMetaRow(
          'Answer',
          <div className="space-y-2.5">
            {askedQuestionItems.map((item, i) => (
              <div key={`${i}-${item.question}`}>
                <div className="text-[12px] leading-relaxed text-zinc-700">{item.question}</div>
                {item.answer ? (
                  <div className="mt-0.5 text-[12px] leading-relaxed text-zinc-500">
                    {item.answer}
                  </div>
                ) : null}
              </div>
            ))}
          </div>
        )}
      {artifactRef &&
        renderMetaRow(
          'Result',
          <div className="flex flex-wrap gap-2 items-center">
            <span className="bg-zinc-100 text-zinc-700 px-2 py-0.5 rounded text-[11px]">
              {artifactRef.summary ?? artifactRef.reference_id}
            </span>
            {artifactRef.fetch_tool_name ? (
              <span className="text-zinc-400 text-[11px]">{artifactRef.fetch_tool_name}</span>
            ) : null}
          </div>
        )}
      {(bookkeepingConfidence != null ||
        bookkeepingMatchCount != null ||
        bookkeepingOverallScore != null) &&
        renderMetaRow(
          'Match',
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {bookkeepingOverallScore != null ? (
              <span>
                <span className="text-zinc-500">Score</span>
                <span className="ml-2 text-zinc-700 tabular-nums">
                  {formatMatchScore(bookkeepingOverallScore)}
                </span>
              </span>
            ) : null}
            {bookkeepingConfidence != null ? (
              <span>
                <span className="text-zinc-500">Confidence</span>
                <span className="ml-2 text-zinc-700">{bookkeepingConfidence}</span>
              </span>
            ) : null}
            {bookkeepingMatchCount != null ? (
              <span>
                <span className="text-zinc-500">Rows</span>
                <span className="ml-2 text-zinc-700 tabular-nums">{bookkeepingMatchCount}</span>
              </span>
            ) : null}
          </div>
        )}
      {(bookkeepingAccountConfidence != null ||
        bookkeepingCategoryConfidence != null ||
        bookkeepingBasis != null ||
        bookkeepingMatchedTerms.length > 0) &&
        renderMetaRow(
          'Basis',
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {bookkeepingAccountConfidence != null ? (
              <span>
                <span className="text-zinc-500">Account</span>
                <span className="ml-2 text-zinc-700">
                  {bookkeepingAccountConfidence}
                  {bookkeepingAccountScore != null
                    ? ` ${formatMatchScore(bookkeepingAccountScore)}`
                    : ''}
                </span>
              </span>
            ) : null}
            {bookkeepingCategoryConfidence != null ? (
              <span>
                <span className="text-zinc-500">Category</span>
                <span className="ml-2 text-zinc-700">
                  {bookkeepingCategoryConfidence}
                  {bookkeepingCategoryScore != null
                    ? ` ${formatMatchScore(bookkeepingCategoryScore)}`
                    : ''}
                </span>
              </span>
            ) : null}
            {bookkeepingBasis != null ? (
              <span>
                <span className="text-zinc-500">Source</span>
                <span className="ml-2 text-zinc-700">{bookkeepingBasis}</span>
              </span>
            ) : null}
            {bookkeepingMatchedTerms.length > 0 ? (
              <span>
                <span className="text-zinc-500">Matched</span>
                <span className="ml-2 text-zinc-700">{bookkeepingMatchedTerms.join(', ')}</span>
              </span>
            ) : null}
          </div>
        )}
      {bookkeepingMatches.length > 0 &&
        renderMetaRow(
          'Matches',
          <div className="space-y-2">
            {bookkeepingMatches.map((item, i) => (
              <div
                key={`${item.date}-${item.description}-${i}`}
                className="text-[12px] text-zinc-600"
              >
                <div className="text-zinc-700">
                  {item.description || 'Recent transaction'}
                  {item.amount ? (
                    <span className="ml-2 tabular-nums">
                      {item.amount} {item.currency}
                    </span>
                  ) : null}
                </div>
                <div className="text-zinc-500">
                  {[item.date, item.sourceAccount, item.categoryPath].filter(Boolean).join(' · ')}
                </div>
              </div>
            ))}
          </div>
        )}
      {hasShockParams &&
        renderMetaRow(
          'Shock',
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {shockProfile && (
              <span>
                <span className="text-zinc-500">Profile</span>
                <span className="ml-2 font-mono text-[12px] text-zinc-700 tracking-tight">
                  {shockProfile}
                </span>
              </span>
            )}
            {shockIncomeDisplay && (
              <span>
                <span className="text-zinc-500">Income</span>
                <span className="ml-2 text-zinc-700 tabular-nums">{shockIncomeDisplay}</span>
              </span>
            )}
            {shockExpenseDisplay && (
              <span>
                <span className="text-zinc-500">Expense</span>
                <span className="ml-2 text-zinc-700 tabular-nums">{shockExpenseDisplay}</span>
              </span>
            )}
          </div>
        )}
      {reasoning &&
        renderMetaRow('Reason', <span className="text-zinc-500 text-[12px]">{reasoning}</span>)}
    </div>
  )

  return (
    <div className="py-0">
      {hasMetadata ? (
        <button
          type="button"
          onClick={() => setIsExpanded((v) => !v)}
          aria-expanded={isExpanded}
          aria-controls={panelId}
          aria-label={askedQuestionItems.length > 0 ? displayAction : undefined}
          className="group flex w-full items-baseline justify-between gap-4 text-left focus-visible:outline-none cursor-pointer"
        >
          <div className="min-w-0 flex-1">{header}</div>
          {headerMeta && (
            <span className="shrink-0 text-[11px] text-zinc-400 select-none whitespace-nowrap">
              {headerMeta}
            </span>
          )}
        </button>
      ) : (
        <div className="flex items-baseline justify-between gap-4 text-[13px] text-zinc-700 leading-relaxed">
          <div className="min-w-0 flex-1">{staticHeader}</div>
          {headerMeta && (
            <span className="text-[11px] text-zinc-400 select-none whitespace-nowrap">
              {headerMeta}
            </span>
          )}
        </div>
      )}
      <AnimatePresence initial={false}>
        {isExpanded && (
          <motion.div
            id={panelId}
            initial={shouldReduceMotion ? false : { opacity: 0, maxHeight: 0 }}
            animate={{ opacity: 1, maxHeight: TOOL_METADATA_PANEL_MAX_HEIGHT_PX }}
            exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0, maxHeight: 0 }}
            transition={
              shouldReduceMotion
                ? { duration: 0 }
                : { duration: COLLAPSE_TRANSITION_SEC, ease: [...THINKING_TIMELINE_EASE] }
            }
            className="overflow-hidden"
          >
            {metadataPanel}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

const isReasoningDelta = (e: ThinkingTimelineEvent): e is ReasoningDeltaEvent =>
  'type' in e && e.type === 'reasoning_delta'

const isLogChunk = (e: ThinkingTimelineEvent): e is LogChunk => 'type' in e && e.type === 'log'

/**
 * Thinking timelines usually end with tool `log` chunks, so `steps.at(-1)` often has no `elapsed_ms`.
 * Completed UI must not use `Date.now() - startTime` (unbounded while the page is open).
 *
 * `normalizeThinkingTimeline` defaults missing `elapsed_ms` on reasoning_delta to **0**, so treat `<= 0`
 * as "unknown" here — otherwise we lock the label to `0s` and skip log / duration / timestamp fallbacks.
 */
const maxReasoningElapsedMs = (steps: ThinkingTimelineEvent[]): number | undefined => {
  let max: number | undefined
  for (const e of steps) {
    if (!isReasoningDelta(e)) continue
    const v = e.elapsed_ms
    if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) continue
    if (max === undefined || v > max) max = v
  }
  return max
}

const maxPositiveStepElapsedMs = (steps: ThinkingTimelineEvent[]): number | undefined => {
  let max: number | undefined
  for (const e of steps) {
    if (!('elapsed_ms' in e)) continue
    const v = (e as { elapsed_ms?: unknown }).elapsed_ms
    if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) continue
    if (max === undefined || v > max) max = v
  }
  return max
}

/** Frozen wall duration from timeline timestamps (last event − thinking start), when both look like epoch ms. */
const thinkingDurationMsFromTimestamps = (
  steps: ThinkingTimelineEvent[],
  thinkingStartMs: number
): number | undefined => {
  if (!Number.isFinite(thinkingStartMs) || thinkingStartMs < 1_000_000_000_000) return undefined
  let maxTs: number | undefined
  for (const s of steps) {
    if (!('timestamp' in s) || typeof s.timestamp !== 'number' || !Number.isFinite(s.timestamp))
      continue
    if (s.timestamp < 1_000_000_000_000) continue
    if (maxTs === undefined || s.timestamp > maxTs) maxTs = s.timestamp
  }
  if (maxTs === undefined || maxTs < thinkingStartMs) return undefined
  const span = maxTs - thinkingStartMs
  if (span <= 0 || span > 86_400_000) return undefined
  return span
}

/** RAG "Retrieved … context" rows — hidden from the timeline (older sessions may still have them). */
const RETRIEVED_CONTEXT_ACTION_RE = /^Retrieved [\w_]+ context$/

interface ThinkingBlockProps {
  steps: ThinkingTimelineEvent[]
  runTimeline?: RunTimelineItem[]
  messageScopeId?: string
  startTime: number
  isComplete: boolean
  reasoningText?: string
  /** End-to-end run duration when deltas omit elapsed (common for history). */
  completedDurationMs?: number | null
  /** Run-level token accounting from run_completed. */
  usage?: UsageSummary | null
  /** Model id used to price the run (from run_completed.provider_model). */
  pricingModelId?: string | null
  /** Facts referenced by ordered commentary entries. */
  facts?: FactRow[]
  verifiedClaims?: VerifiedClaim[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
  /** Rich renderer used by the ordered runtime timeline (permissions, proposals, etc.). */
  renderRunItem?: (
    item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
    context: { isActive: boolean }
  ) => ReactNode
  /** Keep completed blocks open when they still contain an action the user must take. */
  collapseOnComplete?: boolean
}

const ThinkingBlockComponent = ({
  steps,
  runTimeline = [],
  messageScopeId = 'thinking',
  startTime,
  isComplete,
  completedDurationMs,
  usage,
  pricingModelId,
  facts,
  verifiedClaims,
  selectedFactId,
  onFactSelect,
  renderRunItem,
  collapseOnComplete = true,
}: ThinkingBlockProps) => {
  const [isExpanded, setIsExpanded] = useState(() => !isComplete || !collapseOnComplete)
  const [elapsed, setElapsed] = useState(0)
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const rootRef = useRef<HTMLDivElement | null>(null)
  const latestReserveRef = useRef<HTMLElement | null>(null)
  const pendingToggleMetricsRef = useRef<ThinkingToggleMetrics | null>(null)
  useLayoutEffect(() => {
    if (isComplete && collapseOnComplete) {
      setIsExpanded(false)
    }
  }, [collapseOnComplete, isComplete])
  useLayoutEffect(() => {
    const metrics = pendingToggleMetricsRef.current
    if (!metrics) {
      return
    }
    pendingToggleMetricsRef.current = null
    adjustThinkingToggleSpacer(metrics)
  }, [isExpanded])
  useEffect(
    () => () => {
      const reserve = latestReserveRef.current
      const reserveHeightBefore = readPixelHeight(reserve)
      if (reserve && reserveHeightBefore > 0) {
        reserve.style.height = '0px'
      }
    },
    []
  )
  useEffect(() => {
    if (!isComplete) {
      return
    }
    const maxDelta = maxReasoningElapsedMs(steps)
    const lastStep = steps[steps.length - 1]
    const lastStepElapsed =
      lastStep &&
      'elapsed_ms' in lastStep &&
      typeof (lastStep as { elapsed_ms?: unknown }).elapsed_ms === 'number' &&
      Number.isFinite((lastStep as { elapsed_ms: number }).elapsed_ms) &&
      (lastStep as { elapsed_ms: number }).elapsed_ms > 0
        ? (lastStep as { elapsed_ms: number }).elapsed_ms
        : undefined
    const maxAnyElapsed = maxPositiveStepElapsedMs(steps)
    const fromTimestamps = thinkingDurationMsFromTimestamps(steps, startTime)

    let resolved = 0
    if (typeof maxDelta === 'number') {
      resolved = maxDelta
    } else if (typeof lastStepElapsed === 'number') {
      resolved = lastStepElapsed
    } else if (typeof maxAnyElapsed === 'number') {
      resolved = maxAnyElapsed
    } else if (
      typeof completedDurationMs === 'number' &&
      Number.isFinite(completedDurationMs) &&
      completedDurationMs > 0
    ) {
      resolved = completedDurationMs
    } else if (typeof fromTimestamps === 'number') {
      resolved = fromTimestamps
    }
    setElapsed(resolved)
  }, [isComplete, steps, completedDurationMs, startTime])

  const interleaved = useMemo(() => {
    const logSteps = steps.filter(isLogChunk)
    const getTool = (s: LogChunk) =>
      typeof (s.metadata as Record<string, unknown>)?.tool === 'string'
        ? (s.metadata as Record<string, string>).tool
        : null
    const completedTools = new Set(
      logSteps
        .filter((s) => s.action.startsWith('Completed ') && getTool(s))
        .map((s) => getTool(s) as string)
    )
    const getCallId = (s: LogChunk) =>
      typeof (s.metadata as Record<string, unknown>)?.call_id === 'string'
        ? (s.metadata as Record<string, string>).call_id
        : null
    const completedCallIds = new Set(
      logSteps
        .filter((s) => s.action.startsWith('Completed ') && getCallId(s))
        .map((s) => getCallId(s) as string)
    )
    const askedQuestionCallIds = new Set(
      logSteps
        .filter((s) => /^Asked\s+\d+\s+questions?$/.test(s.action) && getCallId(s))
        .map((s) => getCallId(s) as string)
    )

    const isGraphInfraNoise = (step: LogChunk): boolean => {
      const meta = (step.metadata ?? {}) as Record<string, unknown>
      if (meta.phase && meta.status) return true
      if (meta.graph) return true
      if (step.action === 'Response ready') return true
      return false
    }

    const segments: InterleavedSegment[] = []
    for (const event of steps) {
      if (isReasoningDelta(event)) continue
      if (!isLogChunk(event)) continue

      if (event.action === 'Model reasoning') continue
      if (isGraphInfraNoise(event)) continue
      if (isUserHiddenRuntimeSkillStep(event)) continue
      if (RETRIEVED_CONTEXT_ACTION_RE.test(event.action.trim())) continue
      if (event.action.startsWith('Calling ')) {
        // Prefer call_id so a second in-flight call of an already-completed
        // tool still renders; fall back to tool name for legacy rows.
        const callId = getCallId(event)
        if (callId) {
          if (completedCallIds.has(callId)) continue
        } else {
          const tool = getTool(event)
          if (tool && completedTools.has(tool)) continue
        }
      }
      if (event.action === 'Asking question') {
        const callId = getCallId(event)
        if (callId && askedQuestionCallIds.has(callId)) continue
      }
      const prev = segments[segments.length - 1]
      const prevTool = prev ? getTool(prev.step) : null
      if (prev?.step.action === event.action && prevTool === getTool(event)) {
        // Same action + tool is only a duplicate when it is the same
        // invocation. Repeated calls of one tool (e.g. two `Skill` loads
        // whose result rows share the action "Completed Skill") carry
        // distinct call_ids and must both render.
        const prevCallId = getCallId(prev.step)
        const callId = getCallId(event)
        const sameInvocation = prevCallId === null || callId === null || prevCallId === callId
        if (sameInvocation) continue
      }
      segments.push({ kind: 'tool', step: event })
    }

    return segments
  }, [steps])

  const hasContent = interleaved.length > 0 || runTimeline.length > 0
  const hasActiveRunTimelineItem = runTimeline.some(
    (item) =>
      item.kind === 'activity' ||
      item.kind === 'tool' ||
      item.kind === 'ask_question' ||
      item.kind === 'proposal' ||
      item.kind === 'verification'
  )
  const activeInterleavedIndex =
    !isComplete && !hasActiveRunTimelineItem ? interleaved.length - 1 : -1

  const elapsedDuration = formatElapsedDuration(elapsed)

  const runCostLabel = useMemo(
    () => formatRunCostSummary(usage, pricingModelId),
    [usage, pricingModelId]
  )

  const runCostTitle = useMemo(() => {
    if (!usage || runCostLabel == null) {
      return undefined
    }
    const tier = resolveLlmPricingTier(pricingModelId)
    const model = pricingModelId?.trim() || 'default'
    const input = usage.input_tokens ?? 0
    const cachedInput = usage.cached_input_tokens ?? 0
    const output = usage.output_tokens ?? 0
    const reasoning = usage.reasoning_tokens ?? 0
    return [
      `Estimated synthesis cost (${model})`,
      `${input.toLocaleString()} input (${cachedInput.toLocaleString()} cached) · ${output.toLocaleString()} output · ${reasoning.toLocaleString()} reasoning tokens`,
      `$${tier.inputPerMTok}/MTok in · $${tier.outputPerMTok}/MTok out`,
      'This run only. Open AI usage in Settings for every Vestry AI request.',
    ].join('\n')
  }, [usage, pricingModelId, runCostLabel])

  useLayoutEffect(() => {
    const root = rootRef.current
    const scroller = root?.closest('[data-chat-scroll-container]') as HTMLElement | null
    const reserve = scroller?.querySelector('[data-chat-collapse-reserve]') as HTMLElement | null
    latestReserveRef.current = reserve
  })

  const timelineFadeTransition = shouldReduceMotion
    ? { duration: 0 }
    : { duration: THINKING_TIMELINE_FADE_SEC, ease: THINKING_TIMELINE_EASE }

  const timeline = (
    <div>
      {interleaved.length > 0 ? (
        <div className="space-y-3 py-0.5">
          <AnimatePresence mode="popLayout">
            {interleaved.map((seg, i) => {
              const step = seg.step
              return (
                <motion.div
                  key={toolTimelineKey(step, i)}
                  layout={false}
                  initial={shouldReduceMotion ? false : { opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ opacity: timelineFadeTransition }}
                >
                  <ToolActivityRow step={step} isActive={i === activeInterleavedIndex} />
                </motion.div>
              )
            })}
          </AnimatePresence>
        </div>
      ) : null}
      <RunActivityTimeline
        items={runTimeline}
        active={!isComplete}
        messageScopeId={messageScopeId}
        facts={facts}
        verifiedClaims={verifiedClaims}
        selectedFactId={selectedFactId}
        onFactSelect={onFactSelect}
        renderItem={
          renderRunItem ??
          ((item, context) =>
            'step' in item ? (
              <ToolActivityRow step={item.step} isActive={context.isActive} />
            ) : null)
        }
      />
    </div>
  )

  const previewWindow = isExpanded ? (
    <section id={panelId} aria-label="Work timeline" className="mt-3 pr-1">
      {timeline}
    </section>
  ) : null

  if (!hasContent && !isComplete) {
    return (
      <div ref={rootRef} className="my-4" data-thinking-panel>
        <span className="flex items-center text-left">
          <span className="inline-flex items-baseline gap-1 text-sm text-zinc-800">
            <span className="inline-flex items-baseline">
              <Shimmer as="span">Working</Shimmer>
            </span>
          </span>
        </span>
      </div>
    )
  }

  return (
    <div ref={rootRef} className="my-4" data-thinking-panel>
      {isComplete ? (
        <>
          <button
            type="button"
            onClick={(event) => {
              pendingToggleMetricsRef.current = captureThinkingToggleMetrics(event.currentTarget)
              setIsExpanded((value) => !value)
            }}
            aria-expanded={isExpanded}
            aria-controls={panelId}
            className="group flex items-center gap-2 text-left transition-colors focus-visible:outline-none cursor-pointer"
          >
            <span
              className="py-0 text-sm text-zinc-500 group-hover:text-zinc-800 transition-colors"
              title={runCostTitle}
            >
              Worked for {elapsedDuration}
            </span>
            <motion.span
              aria-hidden="true"
              animate={{ rotate: isExpanded ? 90 : 0 }}
              transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
              className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity"
            >
              <ChevronRightIcon className="h-3.5 w-3.5" strokeWidth={1.5} />
            </motion.span>
          </button>
          {previewWindow}
        </>
      ) : (
        <>
          <button
            type="button"
            onClick={(event) => {
              pendingToggleMetricsRef.current = captureThinkingToggleMetrics(event.currentTarget)
              setIsExpanded((v) => !v)
            }}
            aria-expanded={isExpanded}
            aria-controls={panelId}
            className="group flex items-center gap-2 text-left transition-colors focus-visible:outline-none cursor-pointer"
          >
            <span className="text-sm text-zinc-800 inline-flex items-baseline gap-1">
              <span className="inline-flex items-baseline">Working</span>
            </span>
            <motion.span
              aria-hidden="true"
              animate={{ rotate: isExpanded ? 90 : 0 }}
              transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
              className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity"
            >
              <ChevronRightIcon className="h-3.5 w-3.5" strokeWidth={1.5} />
            </motion.span>
          </button>
          {previewWindow}
        </>
      )}
    </div>
  )
}

const areThinkingBlockPropsEqual = (prev: ThinkingBlockProps, next: ThinkingBlockProps): boolean =>
  prev.steps === next.steps &&
  prev.runTimeline === next.runTimeline &&
  prev.messageScopeId === next.messageScopeId &&
  prev.startTime === next.startTime &&
  prev.isComplete === next.isComplete &&
  prev.reasoningText === next.reasoningText &&
  prev.completedDurationMs === next.completedDurationMs &&
  prev.usage === next.usage &&
  prev.pricingModelId === next.pricingModelId &&
  prev.facts === next.facts &&
  prev.verifiedClaims === next.verifiedClaims &&
  prev.selectedFactId === next.selectedFactId &&
  prev.onFactSelect === next.onFactSelect &&
  prev.renderRunItem === next.renderRunItem &&
  prev.collapseOnComplete === next.collapseOnComplete

export const ThinkingBlock = memo(ThinkingBlockComponent, areThinkingBlockPropsEqual)
ThinkingBlock.displayName = 'ThinkingBlock'
