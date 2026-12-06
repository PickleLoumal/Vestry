import { marketActivityLabel } from './marketActivity'
import { WebSearchActivity, webToolAction } from './WebSearchActivity'
import { pluginForTool } from '@/lib/pluginPresentation'
import { GmailActivity } from './GmailActivity'
import { MessagesActivity } from './MessagesActivity'
import { MemoryActivity } from './MemoryActivity'
import { SkillActivity } from './SkillActivity'
import { ClarificationActivity } from './ClarificationActivity'
import { Shimmer } from '@/components/ai-elements/shimmer'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { FileText } from '@/components/icons/AppIcons'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { EvidenceMarkdownInline } from '@/components/widgets/AttributedAnswerRenderer'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { LogChunk, NormalizedToolDisplay } from '@/shared/api/streaming'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { motion, useReducedMotion } from 'framer-motion'
import { Fragment, memo, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AnalysisActivity } from './AnalysisActivity'
import { legacyToolActivityDetails, presentToolActivityStep, runTimelineFromThinkingSteps } from './chatStreamUtils'
import { activePreparationLabel } from './workActivity'
import { NativeVqlRow } from './NativeVqlRow'
import { modelActivityTitle, ToolActivityHost, ToolResultDisclosure } from './ToolActivityHost'
import { isNativeVqlTool } from './vqlActivity'
import { useChatScrollLayoutChange, useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import { SteeringUserMessageBubble } from './TranscriptRow'
import {
  RunActivityTimeline,
  type RunActivityItem,
  type RunTimelineRenderContext,
  projectRunActivities,
} from './RunActivityTimeline'
import type {
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolActivityDetails,
} from './types'

const EMPTY_RUN_TIMELINE: RunTimelineItem[] = []
const EMPTY_TOOL_EVIDENCE: MaterializedToolEvidence[] = []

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
  /** Evidence group; contiguous runs shape section breaks in the UI. */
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

type LedgerTransactionDisplayRow = {
  id: string
  date: string
  description: string
  category: string | null
  account: string | null
  amount: number | string | null
  currency: string | null
}

type LedgerAccountDisplayRow = {
  id: string
  name: string
  type: string | null
  balance: number | string | null
  currency: string | null
  lastActivityDate: string | null
}

type GoalPortfolioDisplayRow = {
  id: string
  title: string
  lifecycle: string | null
  health: string | null
  priority: string | null
  fundingAmount: number | string | null
  fundingCurrency: string | null
}

type StandardToolTableCell = {
  value: number | string | null
  currency?: string | null
  format?: 'money' | 'state' | 'percent' | 'text' | 'evidence'
  href?: string
}

type StandardToolTableData = {
  ariaLabel: string
  caption?: string
  emptyMessage?: string
  columns: Array<{ key: string; label: string; align?: 'left' | 'right' }>
  rows: Array<{ key: string; cells: Record<string, StandardToolTableCell> }>
}

type ToolDisplayMetadata = NormalizedToolDisplay

const toStringValue = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value : null

const toDecimalValue = (value: unknown): string | number | null => {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value !== 'string' || !/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value.trim())) {
    return null
  }
  return value.trim()
}

const toNumberValue = (value: unknown): number | null => {
  const decimal = toDecimalValue(value)
  if (decimal == null) return null
  const parsed = Number(decimal)
  return Number.isFinite(parsed) ? parsed : null
}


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

const formatNumber = (value: number, options: Intl.NumberFormatOptions = {}) =>
  new Intl.NumberFormat('en-US', options).format(value)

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

  return <MoneyParts amount={amount.numberText.replaceAll(',', '')} currency={amount.currency} />
}

const renderStandardToolTable = (
  table: StandardToolTableData,
  liveEvidence: MaterializedToolEvidence[]
): ReactNode => (
  <VestryDataTable aria-label={table.ariaLabel} className="min-w-[640px]">
    {table.caption ? (
      <caption className="px-4 py-2.5 text-left text-muted-foreground [overflow-wrap:anywhere]">
        {table.caption}
      </caption>
    ) : null}
    <thead>
      <tr>
        {table.columns.map((column) => (
          <th
            key={column.key}
            scope="col"
            className={column.align === 'right' ? 'text-right' : undefined}
          >
            {column.label}
          </th>
        ))}
      </tr>
    </thead>
    <tbody>
      {table.rows.length === 0 && table.emptyMessage ? (
        <tr>
          <td colSpan={table.columns.length}>{table.emptyMessage}</td>
        </tr>
      ) : null}
      {table.rows.map((row) => (
        <tr key={row.key}>
          {table.columns.map((column, index) => {
            const cell = row.cells[column.key] ?? { value: null }
            const className = `${column.align === 'right' ? 'text-right tabular-nums' : ''}${
              index > 0 && cell.format !== 'money' ? ' text-muted-foreground' : ''
            }${cell.format === 'text' ? ' whitespace-pre-wrap [overflow-wrap:anywhere]' : ''}`.trim()
            const content =
              cell.format === 'money'
                ? renderExpenseAmount(cell.value, cell.currency)
                : cell.format === 'state'
                  ? formatResultState(toStringValue(cell.value))
                  : cell.format === 'percent' && typeof cell.value === 'number'
                    ? formatPercentValue(cell.value)
                    : cell.format === 'evidence' && typeof cell.value === 'string'
                      ? (
                          <EvidenceMarkdownInline markdown={cell.value} liveEvidence={liveEvidence} />
                        )
                      : (cell.value ?? '—')
            const linkedContent = cell.href ? (
              <a
                key={`link-${column.key}`}
                href={cell.href}
                target="_blank"
                rel="noopener noreferrer"
                className="underline decoration-disabled underline-offset-2 hover:text-strong"
              >
                {content}
              </a>
            ) : (
              content
            )
            return index === 0 ? (
              <th key={column.key} scope="row" className={className || undefined}>
                {linkedContent}
              </th>
            ) : (
              <td key={column.key} className={className || undefined}>
                {linkedContent}
              </td>
            )
          })}
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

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
    <VestryDataTable aria-label="Expense breakdown">
      <colgroup>
        <col className={showDateRange ? 'w-[38%]' : 'w-[58%]'} />
        {showDateRange ? <col className="w-[26%]" /> : null}
        <col className={showDateRange ? 'w-[22%]' : 'w-[24%]'} />
        <col className={showDateRange ? 'w-[14%]' : 'w-[18%]'} />
      </colgroup>
      <thead>
        <tr className="text-left text-muted-foreground">
          <th scope="col">Category</th>
          {showDateRange ? <th scope="col">Date range</th> : null}
          <th scope="col" className="text-right">
            Amount
          </th>
          <th scope="col" className="text-right">
            Share
          </th>
        </tr>
      </thead>
      <tbody>
        {data.rows.map((row) => (
          <tr key={row.category}>
            <th scope="row">{row.category}</th>
            {showDateRange ? (
              <td className="text-muted-foreground">{row.dateRange ?? data.totalDateRange ?? '—'}</td>
            ) : null}
            <td className="text-right tabular-nums">
              {renderExpenseAmount(row.amount, row.currency ?? data.totalCurrency)}
            </td>
            <td className="text-right tabular-nums text-muted-foreground">
              {formatExpenseShare(row.share)}
            </td>
          </tr>
        ))}
        {data.total != null ? (
          <tr>
            <th scope="row" className="text-strong">
              Total expense
            </th>
            {showDateRange ? <td className="text-muted-foreground">{data.totalDateRange ?? '—'}</td> : null}
            <td className="text-right font-medium tabular-nums text-strong">
              {renderExpenseAmount(data.total, data.totalCurrency)}
            </td>
            <td className="text-right tabular-nums text-muted-foreground">100%</td>
          </tr>
        ) : null}
      </tbody>
    </VestryDataTable>
  )
}

const ledgerTransactionRowsFromMetadata = (
  toolName: string | null,
  metadata: MetadataValue
): LedgerTransactionDisplayRow[] => {
  if (toolName?.split('.').pop() !== 'ledger_transactions_query') return []
  if (!Array.isArray(metadata.items)) return []

  return metadata.items.flatMap((value, index) => {
    const item = asRecord(value)
    if (!item) return []
    const description = toStringValue(item.description)
    const date = toStringValue(item.transaction_date)
    if (!description || !date) return []
    return [
      {
        id: toStringValue(item.transaction_id) ?? `${date}-${description}-${index}`,
        date,
        description,
        category: toStringValue(item.category),
        account:
          toStringValue(item.account_name) ??
          toStringValue(item.source_account) ??
          toStringValue(item.destination_account),
        amount:
          typeof item.amount === 'number' || typeof item.amount === 'string' ? item.amount : null,
        currency: toStringValue(item.currency),
      },
    ]
  })
}

const renderLedgerTransactionsTable = (rows: LedgerTransactionDisplayRow[]): ReactNode => (
  <VestryDataTable aria-label="Ledger transactions" className="min-w-[680px]">
    <colgroup>
      <col className="w-[16%]" />
      <col className="w-[29%]" />
      <col className="w-[20%]" />
      <col className="w-[19%]" />
      <col className="w-[16%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Date</th>
        <th scope="col">Description</th>
        <th scope="col">Category</th>
        <th scope="col">Account</th>
        <th scope="col" className="text-right">
          Amount
        </th>
      </tr>
    </thead>
    <tbody>
      {rows.map((row) => (
        <tr key={row.id}>
          <td className="whitespace-nowrap text-subtle">{row.date}</td>
          <th scope="row" className="truncate" title={row.description}>
            {row.description}
          </th>
          <td className="truncate text-muted-foreground" title={row.category ?? undefined}>
            {row.category ?? '—'}
          </td>
          <td className="truncate text-muted-foreground" title={row.account ?? undefined}>
            {row.account ?? '—'}
          </td>
          <td className="whitespace-nowrap text-right tabular-nums">
            {renderExpenseAmount(row.amount, row.currency)}
          </td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

const formatResultState = (value: string | null): string =>
  value
    ? value
        .toLowerCase()
        .replaceAll('_', ' ')
        .replace(/\b\w/g, (letter) => letter.toUpperCase())
        .trim()
    : '—'

const ledgerAccountRowsFromMetadata = (
  toolName: string | null,
  metadata: MetadataValue
): LedgerAccountDisplayRow[] => {
  if (toolName?.split('.').pop() !== 'ledger_accounts_read' || !Array.isArray(metadata.accounts)) {
    return []
  }
  return metadata.accounts.flatMap((value, index) => {
    const account = asRecord(value)
    if (!account) return []
    const name = toStringValue(account.name)
    if (!name) return []
    return [
      {
        id: toStringValue(account.id) ?? `account-${index}`,
        name,
        type: toStringValue(account.type),
        balance:
          typeof account.current_balance === 'number' || typeof account.current_balance === 'string'
            ? account.current_balance
            : null,
        currency: toStringValue(account.currency_code),
        lastActivityDate: toStringValue(account.last_activity_date),
      },
    ]
  })
}

const renderLedgerAccountsTable = (rows: LedgerAccountDisplayRow[]): ReactNode => (
  <VestryDataTable aria-label="Ledger accounts" className="min-w-[640px]">
    <colgroup>
      <col className="w-[40%]" />
      <col className="w-[20%]" />
      <col className="w-[20%]" />
      <col className="w-[20%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Account</th>
        <th scope="col">Type</th>
        <th scope="col">Last activity</th>
        <th scope="col" className="text-right">
          Balance
        </th>
      </tr>
    </thead>
    <tbody>
      {rows.map((row) => (
        <tr key={row.id}>
          <th scope="row">{row.name}</th>
          <td className="text-muted-foreground">{formatResultState(row.type)}</td>
          <td className="whitespace-nowrap text-subtle">{row.lastActivityDate ?? '—'}</td>
          <td className="whitespace-nowrap text-right tabular-nums">
            {renderExpenseAmount(row.balance, row.currency)}
          </td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

const bookkeepingTablesFromMetadata = (metadata: MetadataValue): StandardToolTableData[] => {
  const textCell = (value: unknown, format?: 'state'): StandardToolTableCell => ({
    value: typeof value === 'number' || typeof value === 'string' ? value : null,
    format,
  })
  const topAccount = asRecord(metadata.top_account)
  const topCategory = asRecord(metadata.top_category)
  const defaults: StandardToolTableData['rows'] = []
  const pushDefault = (
    key: string,
    field: string,
    suggestion: unknown,
    confidence: unknown,
    support: unknown
  ) => {
    const normalizedSuggestion =
      Array.isArray(suggestion) && suggestion.length > 0
        ? suggestion.filter((item): item is string => typeof item === 'string').join(', ')
        : suggestion
    if (toStringValue(normalizedSuggestion) == null) return
    defaults.push({
      key,
      cells: {
        field: textCell(field),
        suggestion: textCell(normalizedSuggestion),
        confidence: textCell(confidence, 'state'),
        support: textCell(support),
      },
    })
  }

  pushDefault(
    'account',
    'Account',
    topAccount?.name,
    metadata.top_account_confidence,
    topAccount?.count != null ? `${String(topAccount.count)} matched rows` : null
  )
  pushDefault(
    'category',
    'Category',
    topCategory?.path ?? topCategory?.name,
    metadata.top_category_confidence,
    topCategory?.count != null ? `${String(topCategory.count)} matched rows` : null
  )
  pushDefault(
    'title',
    'Title',
    metadata.suggested_title,
    metadata.title_confidence,
    'Description pattern'
  )
  pushDefault(
    'tags',
    'Tags',
    metadata.suggested_tags,
    metadata.tag_confidence,
    'Matched transaction tags'
  )

  const tables: StandardToolTableData[] = []
  if (defaults.length > 0) {
    tables.push({
      ariaLabel: 'Suggested transaction defaults',
      columns: [
        { key: 'field', label: 'Field' },
        { key: 'suggestion', label: 'Suggestion' },
        { key: 'confidence', label: 'Confidence' },
        { key: 'support', label: 'Support' },
      ],
      rows: defaults,
    })
  }

  const matches = toRecordArray(metadata.recent_matches).flatMap((match, index) => {
    const transactionId = toStringValue(match.transaction_id) ?? `match-${index}`
    const hasVisibleValue = [
      match.description,
      match.amount,
      match.date,
      match.source_account,
      match.category_path,
    ].some((value) => value != null && String(value).trim().length > 0)
    if (!hasVisibleValue) return []
    return [
      {
        key: transactionId,
        cells: {
          date: textCell(match.date),
          description: textCell(match.description),
          account: textCell(match.source_account),
          category: textCell(match.category_path),
          amount: {
            value:
              typeof match.amount === 'number' || typeof match.amount === 'string'
                ? match.amount
                : null,
            currency: toStringValue(match.currency),
            format: 'money' as const,
          },
        },
      },
    ]
  })
  if (matches.length > 0) {
    tables.push({
      ariaLabel: 'Recent transaction matches',
      columns: [
        { key: 'description', label: 'Description' },
        { key: 'date', label: 'Date' },
        { key: 'account', label: 'Account' },
        { key: 'category', label: 'Category' },
        { key: 'amount', label: 'Amount', align: 'right' },
      ],
      rows: matches,
    })
  }

  const confidence = toStringValue(metadata.confidence)
  const matchCount = toNumberValue(metadata.match_count)
  const overallScore = toNumberValue(metadata.overall_score)
  const matchBasis = formatMatchBasis(
    toStringValue(metadata.match_strategy) ?? toStringValue(metadata.match_basis),
    toStringValue(metadata.candidate_source)
  )
  const matchedTerms = uniqueStrings(toStringArray(metadata.matched_terms))
  if (
    confidence != null ||
    matchCount != null ||
    overallScore != null ||
    matchBasis != null ||
    matchedTerms.length > 0
  ) {
    tables.push({
      ariaLabel: 'Transaction match diagnostics',
      columns: [
        { key: 'confidence', label: 'Confidence' },
        { key: 'rows', label: 'Matches', align: 'right' },
        { key: 'score', label: 'Score', align: 'right' },
        { key: 'basis', label: 'Basis' },
        { key: 'terms', label: 'Matched terms' },
      ],
      rows: [
        {
          key: 'match-diagnostics',
          cells: {
            confidence: textCell(confidence, 'state'),
            rows: textCell(matchCount),
            score: textCell(overallScore != null ? formatMatchScore(overallScore) : null),
            basis: textCell(matchBasis),
            terms: textCell(matchedTerms.join(', ')),
          },
        },
      ],
    })
  }
  return tables
}

const standardToolTablesFromMetadata = (
  toolName: string | null,
  metadata: MetadataValue
): StandardToolTableData[] => {
  const name = (toStringValue(metadata.tool_name) ?? toolName)?.split('.').pop()
  const money = (value: unknown, currency: unknown): StandardToolTableCell => ({
    value: typeof value === 'number' || typeof value === 'string' ? value : null,
    currency: toStringValue(currency),
    format: 'money',
  })
  const textCell = (value: unknown, format?: 'state'): StandardToolTableCell => ({
    value: typeof value === 'number' || typeof value === 'string' ? value : null,
    format,
  })

  if (name === 'bookkeeping_suggest_defaults') {
    return bookkeepingTablesFromMetadata(metadata)
  }

  if (name === 'dream_profile_snapshot_read') {
    const profile = asRecord(metadata.profile)
    if (!profile) return []
    const blocks = Array.isArray(profile.blocks) ? profile.blocks.length : 0
    return [
      {
        ariaLabel: 'Dream profile snapshot',
        columns: [
          { key: 'profile', label: 'Profile' },
          { key: 'revision', label: 'Revision' },
          { key: 'blocks', label: 'Blocks', align: 'right' },
          { key: 'status', label: 'Status' },
        ],
        rows: [
          {
            key: toStringValue(metadata.snapshot_id) ?? 'dream-profile-snapshot',
            cells: {
              profile: textCell(toStringValue(profile.title) ?? 'Dream profile'),
              revision: textCell(profile.current_revision_no ?? 0),
              blocks: textCell(blocks),
              status: textCell(metadata.availability ?? 'available', 'state'),
            },
          },
        ],
      },
    ]
  }

  if (name === 'dream_profile_commit') {
    const validationPath = toStringValue(metadata.validation_path)
    if (validationPath) {
      return [
        {
          ariaLabel: 'Dream profile commit validation',
          columns: [
            { key: 'capability', label: 'Capability' },
            { key: 'field', label: 'Field' },
            { key: 'issue', label: 'Issue' },
            { key: 'status', label: 'Status' },
          ],
          rows: [
            {
              key: validationPath,
              cells: {
                capability: textCell('Dream profile commit'),
                field: textCell(validationPath.replace(/^\$\.?/, '')),
                issue: textCell(
                  toStringValue(metadata.validation_keyword) === 'type'
                    ? 'Invalid value type'
                    : 'Invalid arguments'
                ),
                status: textCell('Retry required'),
              },
            },
          ],
        },
      ]
    }

    const decision = toStringValue(metadata.decision)
    const profile = asRecord(metadata.profile)
    if (!decision || !profile) return []
    const conflictCount = Array.isArray(metadata.conflicts) ? metadata.conflicts.length : 0
    return [
      {
        ariaLabel: 'Dream profile commit',
        columns: [
          { key: 'decision', label: 'Decision' },
          { key: 'revision', label: 'Revision' },
          { key: 'change', label: 'New version' },
          { key: 'status', label: 'Status' },
        ],
        rows: [
          {
            key: toStringValue(metadata.evaluation_id) ?? 'dream-profile-commit',
            cells: {
              decision: textCell(decision, 'state'),
              revision: textCell(profile.current_revision_no ?? 0),
              change: textCell(metadata.created_revision === true ? 'Created' : 'Not created'),
              status: textCell(conflictCount > 0 ? `${conflictCount} conflicts` : 'Completed'),
            },
          },
        ],
      },
    ]
  }

  if (name === 'subscription_search') {
    const subscriptions = toRecordArray(metadata.subscriptions)
    if (subscriptions.length === 0) return []
    return [
      {
        ariaLabel: 'Subscription search results',
        columns: [
          { key: 'name', label: 'Subscription' },
          { key: 'frequency', label: 'Frequency' },
          { key: 'due', label: 'Next due' },
          { key: 'amount', label: 'Amount', align: 'right' },
          { key: 'status', label: 'Status' },
        ],
        rows: subscriptions.map((subscription, index) => {
          const schedule = asRecord(subscription.schedule)
          const sourceUrl = toStringValue(subscription.source_url)
          return {
            key: toStringValue(subscription.id) ?? `subscription-search-${index}`,
            cells: {
              name: {
                value: toStringValue(subscription.name) ?? 'Unnamed subscription',
                href: sourceUrl ? toSourceHref(sourceUrl) : undefined,
              },
              frequency: textCell(schedule?.frequency ?? subscription.frequency, 'state'),
              due: textCell(subscription.next_due_date),
              amount: money(subscription.amount, subscription.currency),
              status: textCell(subscription.active === false ? 'paused' : 'active', 'state'),
            },
          }
        }),
      },
    ]
  }

  if (name === 'ledger_merchant_spending_summary') {
    const merchants = toRecordArray(metadata.merchants)
    if (merchants.length === 0) return []
    return [
      {
        ariaLabel: 'Merchant spending',
        columns: [
          { key: 'merchant', label: 'Merchant' },
          { key: 'count', label: 'Transactions', align: 'right' },
          { key: 'average', label: 'Average', align: 'right' },
          { key: 'total', label: 'Total', align: 'right' },
          { key: 'last', label: 'Last transaction' },
        ],
        rows: merchants.map((merchant, index) => ({
          key: toStringValue(merchant.merchant_key) ?? `merchant-${index}`,
          cells: {
            merchant: textCell(merchant.merchant),
            count: textCell(merchant.transaction_count),
            average: money(merchant.average_amount, merchant.currency),
            total: money(merchant.total_amount, merchant.currency),
            last: textCell(merchant.last_transaction_date),
          },
        })),
      },
    ]
  }

  if (name === 'ledger_subscriptions_read') {
    const subscriptions = toRecordArray(metadata.subscriptions)
    if (subscriptions.length === 0) return []
    return [
      {
        ariaLabel: 'Subscriptions',
        columns: [
          { key: 'name', label: 'Subscription' },
          { key: 'account', label: 'Account' },
          { key: 'frequency', label: 'Frequency' },
          { key: 'due', label: 'Next due' },
          { key: 'amount', label: 'Amount', align: 'right' },
        ],
        rows: subscriptions.map((subscription, index) => ({
          key: toStringValue(subscription.id) ?? `subscription-${index}`,
          cells: {
            name: textCell(subscription.name),
            account: textCell(subscription.account_name),
            frequency: textCell(subscription.frequency, 'state'),
            due: textCell(subscription.next_due_date),
            amount: money(subscription.amount, subscription.currency),
          },
        })),
      },
    ]
  }

  if (name === 'ledger_card_statement_read') {
    const cards = toRecordArray(metadata.cards)
    if (cards.length === 0) return []
    return [
      {
        ariaLabel: 'Card statements',
        columns: [
          { key: 'account', label: 'Card' },
          { key: 'cycle', label: 'Cycle' },
          { key: 'due', label: 'Due date' },
          { key: 'statement', label: 'Statement', align: 'right' },
          { key: 'remaining', label: 'Remaining', align: 'right' },
        ],
        rows: cards.flatMap((card, cardIndex) =>
          toRecordArray(card.statements).map((statement, statementIndex) => ({
            key: toStringValue(statement.id) ?? `statement-${cardIndex}-${statementIndex}`,
            cells: {
              account: textCell(card.account_name),
              cycle: textCell(`${statement.cycle_start_date} to ${statement.closing_date}`),
              due: textCell(statement.due_date),
              statement: money(statement.statement_balance, card.currency),
              remaining: money(statement.remaining_due, card.currency),
            },
          }))
        ),
      },
    ]
  }

  if (name === 'ledger_credit_card_payment_options_read') {
    const cards = toRecordArray(metadata.cards)
    const statementRows = cards.flatMap((card, cardIndex) =>
      toRecordArray(card.payable_statements).map((statement, statementIndex) => ({
        key: toStringValue(statement.statement_id) ?? `statement-${cardIndex}-${statementIndex}`,
        cells: {
          account: textCell(card.account_name),
          due: textCell(statement.due_date),
          remaining: money(statement.remaining_due, card.currency),
          minimum: money(statement.minimum_payment_due, card.currency),
          state: textCell(statement.obligation_state, 'state'),
        },
      }))
    )
    const fundingRows = toRecordArray(metadata.funding_accounts).map((account, index) => ({
      key: toStringValue(account.account_id) ?? `funding-${index}`,
      cells: {
        account: textCell(account.account_name),
        balance: money(account.current_balance, account.currency),
      },
    }))
    return [
      ...(statementRows.length
        ? [
            {
              ariaLabel: 'Credit card payment options',
              columns: [
                { key: 'account', label: 'Card' },
                { key: 'due', label: 'Due date' },
                { key: 'remaining', label: 'Remaining', align: 'right' as const },
                { key: 'minimum', label: 'Minimum', align: 'right' as const },
                { key: 'state', label: 'Status' },
              ],
              rows: statementRows,
            },
          ]
        : []),
      ...(fundingRows.length
        ? [
            {
              ariaLabel: 'Funding accounts',
              columns: [
                { key: 'account', label: 'Funding account' },
                { key: 'balance', label: 'Available balance', align: 'right' as const },
              ],
              rows: fundingRows,
            },
          ]
        : []),
    ]
  }

  if (name === 'ledger_upcoming_payments_read') {
    const obligations = toRecordArray(metadata.obligations)
    if (obligations.length === 0) return []
    return [
      {
        ariaLabel: 'Upcoming payments',
        columns: [
          { key: 'due', label: 'Due date' },
          { key: 'name', label: 'Payment' },
          { key: 'type', label: 'Type' },
          { key: 'account', label: 'Account' },
          { key: 'amount', label: 'Amount', align: 'right' },
        ],
        rows: obligations.map((obligation, index) => ({
          key: toStringValue(obligation.occurrence_key) ?? `payment-${index}`,
          cells: {
            due: textCell(obligation.due_date),
            name: textCell(obligation.name),
            type: textCell(obligation.source_type, 'state'),
            account: textCell(obligation.account_name),
            amount: money(obligation.amount, obligation.currency),
          },
        })),
      },
    ]
  }

  if (name === 'budget_get_plan' || name === 'budget_analyze_execution') {
    const categories = toRecordArray(metadata.categories)
    const currency = metadata.currency
    if (categories.length === 0) return []
    const isExecution = name === 'budget_analyze_execution'
    return [
      {
        ariaLabel: isExecution ? 'Budget execution' : 'Budget plan',
        columns: [
          { key: 'category', label: 'Category' },
          { key: 'allocated', label: 'Allocated', align: 'right' },
          ...(isExecution
            ? [
                { key: 'spent', label: 'Spent', align: 'right' as const },
                { key: 'remaining', label: 'Remaining', align: 'right' as const },
                { key: 'utilization', label: 'Utilization', align: 'right' as const },
              ]
            : []),
        ],
        rows: categories.map((category, index) => ({
          key: toStringValue(category.category_id) ?? `budget-category-${index}`,
          cells: {
            category: textCell(category.category_name ?? category.name),
            allocated: money(category.allocated_amount, currency),
            ...(isExecution
              ? {
                  spent: money(category.spent, currency),
                  remaining: money(category.remaining, currency),
                  utilization: {
                    value: toNumberValue(category.utilization_pct),
                    format: 'percent' as const,
                  },
                }
              : {}),
          },
        })),
      },
    ]
  }

  if (name === 'market_quote_history') {
    const summaries = asRecord(metadata.history_summary)
    if (!summaries) return []
    const rows = Object.entries(summaries).flatMap(([ticker, value]) => {
      const summary = asRecord(value)
      if (!summary) return []
      return [
        {
          key: ticker,
          cells: {
            ticker: textCell(ticker),
            period: textCell(summary.period),
            range: textCell(
              toStringValue(summary.start_date) && toStringValue(summary.as_of)
                ? `${summary.start_date} to ${summary.as_of}`
                : summary.as_of
            ),
            return: {
              value: toNumberValue(summary.period_return_percent),
              format: 'percent' as const,
            },
            high: money(summary.period_high, summary.currency),
            low: money(summary.period_low, summary.currency),
            drawdown: {
              value: toNumberValue(summary.max_drawdown_percent),
              format: 'percent' as const,
            },
          },
        },
      ]
    })
    if (rows.length === 0) return []
    return [
      {
        ariaLabel: 'Market history',
        columns: [
          { key: 'ticker', label: 'Ticker' },
          { key: 'period', label: 'Period' },
          { key: 'range', label: 'Date range' },
          { key: 'return', label: 'Return', align: 'right' },
          { key: 'high', label: 'High', align: 'right' },
          { key: 'low', label: 'Low', align: 'right' },
          { key: 'drawdown', label: 'Max drawdown', align: 'right' },
        ],
        rows,
      },
    ]
  }

  if (name === 'goal_factor_catalog_read') {
    const factors = toRecordArray(metadata.factors)
    if (factors.length === 0) return []
    return [
      {
        ariaLabel: 'Goal factor catalog',
        columns: [
          { key: 'factor', label: 'Factor' },
          { key: 'measure', label: 'Measure' },
          { key: 'unit', label: 'Unit' },
          { key: 'direction', label: 'Direction' },
        ],
        rows: factors.map((factor, index) => ({
          key: toStringValue(factor.key) ?? `factor-${index}`,
          cells: {
            factor: textCell(factor.label ?? factor.key),
            measure: textCell(factor.measure, 'state'),
            unit: textCell(factor.unit_kind, 'state'),
            direction: textCell(factor.direction, 'state'),
          },
        })),
      },
    ]
  }

  if (name === 'goal_definition_read') {
    const goal = asRecord(metadata.goal)
    if (!goal) return []
    const definition = asRecord(goal.definition)
    const assessment = asRecord(goal.assessment)
    const funding = asRecord(goal.funding)
    const fundingAccount = asRecord(funding?.funding_account)
    return [
      {
        ariaLabel: 'Goal definition',
        columns: [
          { key: 'goal', label: 'Goal' },
          { key: 'status', label: 'Status' },
          { key: 'priority', label: 'Priority' },
          { key: 'effective', label: 'Effective from' },
          { key: 'health', label: 'Health' },
          { key: 'funding', label: 'Funding', align: 'right' },
        ],
        rows: [
          {
            key: toStringValue(goal.id) ?? 'goal',
            cells: {
              goal: textCell(definition?.title ?? goal.id),
              status: textCell(goal.lifecycle_state, 'state'),
              priority: textCell(definition?.priority, 'state'),
              effective: textCell(definition?.effective_from),
              health: textCell(assessment?.health, 'state'),
              funding: money(funding?.current_amount, fundingAccount?.currency_code),
            },
          },
        ],
      },
    ]
  }

  if (name === 'goal_health_series_read') {
    const series = toRecordArray(metadata.series)
    if (series.length === 0) return []
    return [
      {
        ariaLabel: 'Goal health history',
        columns: [
          { key: 'goal', label: 'Goal' },
          { key: 'status', label: 'Status' },
          { key: 'health', label: 'Current health' },
          { key: 'points', label: 'Periods', align: 'right' },
          { key: 'weakest', label: 'Weakest factor' },
        ],
        rows: series.map((item, index) => ({
          key: toStringValue(item.goal_id) ?? `goal-series-${index}`,
          cells: {
            goal: textCell(item.title),
            status: textCell(item.lifecycle_state, 'state'),
            health: textCell(item.current_or_last_health, 'state'),
            points: textCell(item.point_count),
            weakest: textCell(item.weakest_factor_rule_id),
          },
        })),
      },
    ]
  }

  return []
}

const goalPortfolioRowsFromMetadata = (
  toolName: string | null,
  metadata: MetadataValue
): GoalPortfolioDisplayRow[] => {
  const effectiveToolName = toStringValue(metadata.tool_name) ?? toolName
  if (effectiveToolName?.split('.').pop() !== 'goal_portfolio_read') return []
  if (!Array.isArray(metadata.goals)) return []

  return metadata.goals.flatMap((value, index) => {
    const goal = asRecord(value)
    if (!goal) return []
    const definition = asRecord(goal.definition)
    const assessment = asRecord(goal.assessment)
    const funding = asRecord(goal.funding)
    const fundingAccount = asRecord(funding?.funding_account)
    const id = toStringValue(goal.id) ?? `goal-${index}`
    return [
      {
        id,
        title: toStringValue(definition?.title) ?? id,
        lifecycle: toStringValue(goal.lifecycle_state),
        health: toStringValue(assessment?.health),
        priority: toStringValue(definition?.priority),
        fundingAmount:
          typeof funding?.current_amount === 'number' || typeof funding?.current_amount === 'string'
            ? funding.current_amount
            : null,
        fundingCurrency:
          toStringValue(fundingAccount?.currency_code) ??
          toStringValue(metadata.reporting_currency),
      },
    ]
  })
}

const renderGoalPortfolioTable = (rows: GoalPortfolioDisplayRow[]): ReactNode => (
  <VestryDataTable aria-label="Goal portfolio">
    <colgroup>
      <col className="w-[34%]" />
      <col className="w-[16%]" />
      <col className="w-[16%]" />
      <col className="w-[14%]" />
      <col className="w-[20%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Goal</th>
        <th scope="col">Status</th>
        <th scope="col">Health</th>
        <th scope="col">Priority</th>
        <th scope="col" className="text-right">
          Funding
        </th>
      </tr>
    </thead>
    <tbody>
      {rows.map((row) => (
        <tr key={row.id}>
          <th scope="row">{row.title}</th>
          <td className="text-muted-foreground">{formatResultState(row.lifecycle)}</td>
          <td className="text-muted-foreground">{formatResultState(row.health)}</td>
          <td className="text-muted-foreground">{formatResultState(row.priority)}</td>
          <td className="text-right tabular-nums">
            {renderExpenseAmount(row.fundingAmount, row.fundingCurrency)}
          </td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

const groupIndicatorsByKey = (
  items: IndicatorValueItem[]
): Array<{ key: string | null; rows: IndicatorValueItem[] }> => {
  const groups = new Map<string | null, IndicatorValueItem[]>()
  for (const item of items) {
    const key = item.group?.trim() || null
    const rows = groups.get(key)
    if (rows) rows.push(item)
    else groups.set(key, [item])
  }
  return Array.from(groups, ([key, rows]) => ({ key, rows }))
}

const renderIndicatorValuesContent = (items: IndicatorValueItem[]): ReactNode => {
  const hasAnyGroup = items.some((x) => x.group != null && String(x.group).trim() !== '')
  const groups = groupIndicatorsByKey(items)
  return (
    <VestryDataTable aria-label="Financial metrics">
      <colgroup>
        {hasAnyGroup ? <col className="w-[22%]" /> : null}
        <col className={hasAnyGroup ? 'w-[42%]' : 'w-[58%]'} />
        <col className={hasAnyGroup ? 'w-[36%]' : 'w-[42%]'} />
      </colgroup>
      <thead>
        <tr>
          {hasAnyGroup ? <th scope="col">Group</th> : null}
          <th scope="col">Metric</th>
          <th scope="col" className="text-right">
            Value
          </th>
        </tr>
      </thead>
      <tbody>
        {groups.flatMap((group, groupIndex) =>
          group.rows.map((item, rowIndex) => (
            <tr key={`${groupIndex}-${rowIndex}-${item.indicator}`}>
              {hasAnyGroup && rowIndex === 0 ? (
                <td className="align-top text-subtle" rowSpan={group.rows.length}>
                  {group.key
                    ? indicatorGroupHeading(group.key).replace(/^./, (c) => c.toUpperCase())
                    : '—'}
                </td>
              ) : null}
              <th scope="row">{formatIndicatorLabel(item.indicator)}</th>
              <td className="text-right tabular-nums text-strong">
                {item.currency
                  ? renderExpenseAmount(item.value ?? null, item.currency)
                  : indicatorValueToText(item)}
              </td>
            </tr>
          ))
        )}
      </tbody>
    </VestryDataTable>
  )
}

const renderTickerValuesTable = (items: TickerValueItem[]): ReactNode => (
  <VestryDataTable aria-label="Market quotes">
    <colgroup>
      <col className="w-[24%]" />
      <col className="w-[28%]" />
      <col className="w-[20%]" />
      <col className="w-[28%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Ticker</th>
        <th scope="col" className="text-right">
          Price
        </th>
        <th scope="col" className="text-right">
          Change
        </th>
        <th scope="col">Source</th>
      </tr>
    </thead>
    <tbody>
      {items.map((item) => (
        <tr key={item.ticker}>
          <th scope="row">{item.ticker}</th>
          <td className="text-right tabular-nums">
            {renderExpenseAmount(item.price ?? null, item.currency)}
          </td>
          <td
            className={`text-right tabular-nums ${
              item.change_percent == null
                ? 'text-subtle'
                : item.change_percent >= 0
                  ? 'text-emerald-ink'
                  : 'text-rose-ink'
            }`}
          >
            {item.change_percent == null ? '—' : formatPercentValue(item.change_percent)}
          </td>
          <td className="truncate text-muted-foreground" title={item.source ?? undefined}>
            {item.source ? toSourceLabel(item.source) : '—'}
          </td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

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

const asRecord = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null

const extractToolDisplayData = (
  toolName: string | null,
  meta: MetadataValue,
  reportingCurrency: string
): ToolDisplayData => {
  const out: ToolDisplayData = { indicatorValues: [], tickerValues: [], reasoning: null }
  if (!toolName) return out
  const prefix = toolName.split('.').pop() ?? toolName

  // ── budget_history_read ──
  if (prefix === 'budget_history_read') {
    const history = asRecord(meta.budget_history)
    const currency = toStringValue(history?.currency) ?? reportingCurrency
    for (const category of toRecordArray(history?.categories)) {
      const label = toStringValue(category.category)
      if (!label) continue
      const monthlyAmounts = asRecord(category.monthly_amounts)
      if (!monthlyAmounts) continue
      for (const month of Object.keys(monthlyAmounts).sort()) {
        const amount = toDecimalValue(monthlyAmounts[month])
        if (amount != null) {
          out.indicatorValues.push({ indicator: label, value: amount, currency, group: month })
        }
      }
    }
  }

  // ── market_fx_rates ──
  if (prefix === 'market_fx_rates') {
    const rate = toNumberValue(meta.rate)
    const base = toStringValue(meta.base_currency)
    const quote = toStringValue(meta.quote_currency)
    if (rate != null && base && quote) {
      out.indicatorValues.push({
        indicator: `${base} → ${quote}`,
        value: `${formatNumber(rate, { maximumFractionDigits: 6 })} ${quote}/${base}`,
      })
    }
  }

  // ── market_macro_indicators ──
  if (prefix === 'market_macro_indicators') {
    for (const observation of toRecordArray(meta.observations)) {
      const metric = toStringValue(observation.metric_id)
      const ratio = toNumberValue(observation.value_ratio)
      if (metric && ratio != null) {
        out.indicatorValues.push({
          indicator: formatIndicatorLabel(metric),
          value: formatPercentValue(ratio * 100),
        })
      }
    }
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

  // ── Canonical quote history: market_data → ticker_values ──
  if (prefix === 'market_quote_history') {
    const marketPriceCurrency =
      typeof meta.price_currency === 'string' ? meta.price_currency.trim().toUpperCase() : ''
    // extracted_price → single indicator
    const ep = meta.extracted_price
    if (typeof ep === 'number' && Number.isFinite(ep) && marketPriceCurrency) {
      out.indicatorValues.push({
        indicator: 'Extracted Price',
        value: `${marketPriceCurrency} ${formatNumber(ep, { maximumFractionDigits: 0 })}`,
      })
    }
    // price_breakdown → indicators
    const pb = asRecord(meta.price_breakdown)
    if (pb && marketPriceCurrency) {
      for (const [label, amount] of Object.entries(pb)) {
        if (typeof amount === 'number' && Number.isFinite(amount)) {
          out.indicatorValues.push({
            indicator: label,
            value: `${marketPriceCurrency} ${formatNumber(amount, { maximumFractionDigits: 0 })}`,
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
        const source =
          typeof entry.source_url === 'string'
            ? entry.source_url
            : typeof entry.source === 'string'
              ? entry.source
              : null
        if (price != null) {
          out.tickerValues.push({ ticker, price, currency, change_percent: changePercent, source })
        }
      }
    }
  }

  return out
}

/** Matches meta rows (`Data` / `Sources`): fixed label column + content. */
const META_ROW_GAP_CLASS = 'gap-3'
const META_LABEL_COL_CLASS = 'w-14 shrink-0'
/** Tool headers stay inline: verb + name with CSS gap (flex collapses bare whitespace). */
const THINKING_SUMMARY_CLASS =
  'vestry-type-normal inline-flex items-baseline text-muted-foreground transition-colors'

/** Fade in/out for timeline rows — matches expand/collapse easing in this file */
const THINKING_TIMELINE_EASE = [0.19, 1, 0.22, 1] as const

const renderMetaRow = (label: string, content: ReactNode) => (
  <div className={`flex items-start ${META_ROW_GAP_CLASS} leading-relaxed`}>
    <span
      className={`${META_LABEL_COL_CLASS} text-[11px] font-medium text-muted-foreground select-none py-0.5`}
    >
      {label}
    </span>
    <div className="min-w-0 flex-1 text-[13px] text-strong font-sans">{content}</div>
  </div>
)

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

/** Normalize tool names for display-label comparisons. */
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

const structuredToolVerb = (display: ToolDisplayMetadata, isActive = false): string => {
  if (display.interaction_kind === 'permission') {
    if (display.state === 'allow' || display.state === 'success') return 'Authorized'
    if (display.state === 'deny' || display.state === 'error') return 'Denied'
    if (display.state === 'passthrough') return 'Bypassed'
    return 'Authorizing'
  }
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

const authoredToolLabel = (display: ToolDisplayMetadata): string | null => {
  const label = display.label?.trim()
  if (!label) return null
  // Older snapshots stored these generated names in the same field as real activity labels.
  if (['Calling', 'Completed', 'Failed'].some(verb => label === `${verb} ${display.user_facing_name}`))
    return null
  return label
}

const hasOwn = (value: Record<string, unknown>, key: string): boolean =>
  Object.prototype.hasOwnProperty.call(value, key)

const TOOL_ACTIVITY_EVENT_KEYS = [
  'tool',
  'display',
  'call_id',
  'duration_ms',
  'arguments',
  'execution_group',
] as const

/** Result payload owns domain fields; the event owns invocation lifecycle fields. */
const mergeToolResultMetadata = (
  eventMetadata: MetadataValue,
  output: Record<string, unknown> | null
): MetadataValue => {
  if (!output) return eventMetadata
  const merged: MetadataValue = { ...eventMetadata, ...output }
  for (const key of TOOL_ACTIVITY_EVENT_KEYS) {
    if (hasOwn(eventMetadata, key)) merged[key] = eventMetadata[key]
  }
  return merged
}

const toolResultText = (
  details: ToolActivityDetails | null,
  display: ToolDisplayMetadata | null
): string | null => {
  if (!details || details.status === 'inProgress') return null
  const summary = toStringValue(details.summary)
  if (summary && summary !== display?.label) return summary
  if (typeof details.output === 'string') return toStringValue(details.output)

  const output = asRecord(details.output)
  const structuredSummary =
    toStringValue(output?.summary_text) ??
    toStringValue(output?.summary) ??
    toStringValue(output?.message)
  if (structuredSummary) return structuredSummary

  if (Array.isArray(details.output)) {
    for (const item of details.output) {
      const content = asRecord(item)
      const text = toStringValue(content?.text)
      if (text && (content?.type === 'inputText' || content?.type === 'outputText')) return text
    }
  }
  return null
}

/** Route specialized activities before computing generic tool tables and metadata. */
export const ToolActivityRow = memo(function ToolActivityRow(props: Parameters<typeof GenericToolActivityRow>[0]) {
  const {isActive = false, leadingVisual} = props
  const rawMetadata = (props.step.metadata ?? {}) as MetadataValue
  const toolName = props.toolName ?? toStringValue(rawMetadata.tool_name) ?? toStringValue(rawMetadata.tool)
  const details = props.details ?? legacyToolActivityDetails(props.step, toolName)
  const step = presentToolActivityStep(props.step, details, toolName)
  if (!step) return null
  const eventMetadata = (step.metadata ?? {}) as MetadataValue
  const metadata = mergeToolResultMetadata(eventMetadata, asRecord(details?.output))
  const effectiveToolName = props.toolName ?? toStringValue(metadata.tool_name) ?? toolName
  const display = toToolDisplayMetadata(metadata.display)
  if (display?.interaction_kind === 'permission') {
    return <GenericToolActivityRow {...props} step={step} />
  }
  // Proposal details already have their own approval surface in the answer.
  // The timeline records preparation only, without a second result disclosure.
  if (effectiveToolName === 'proposal' || (
    display?.interaction_kind === 'proposal' && display.result_surface === 'answer_body'
    && details?.status !== 'error' && display.state !== 'error'
  )) {
    const running = isActive && details?.status !== 'success'
    const label = display
      ? authoredToolLabel(display) ?? `${structuredToolVerb(display, running)} ${display.user_facing_name}`
      : step.action
    const labelContent = label.split(/(\b\d+\b)/).map((part, index) => index % 2
      ? <span key={index} className="text-foreground">{part}</span> : part)
    return <div className="vestry-type-normal flex min-w-0 items-center gap-1.5 text-[color:var(--vcw-body)]" data-work-status-text>
      <FileText className="size-4 shrink-0" aria-hidden />
      {running ? <Shimmer as="span" cadenced>{label}</Shimmer> : <span>{labelContent}</span>}
    </div>
  }
  if (effectiveToolName && isNativeVqlTool(effectiveToolName)) {
    return <NativeVqlRow toolName={effectiveToolName} details={details} metadata={metadata}
      timelineActive={props.timelineActive} isActive={props.isActive}
      activityTitle={modelActivityTitle(display, details?.status)}
      leadingVisual={leadingVisual} liveEvidence={props.liveEvidence} />
  }
  if (effectiveToolName?.split('.').pop() === 'ask_user_question' || metadata.kind === 'ask_user_question_result') {
    return <ClarificationActivity metadata={metadata} details={details} isActive={isActive} liveEvidence={props.liveEvidence ?? EMPTY_TOOL_EVIDENCE} />
  }
  if (effectiveToolName?.split('.').pop() === 'Skill') {
    return <SkillActivity metadata={metadata} details={details} isActive={isActive} leadingVisual={leadingVisual} />
  }
  if (effectiveToolName?.split('.').pop()?.startsWith('memories_')) {
    return <MemoryActivity toolName={effectiveToolName.split('.').pop()!} metadata={metadata} details={details} isActive={isActive} leadingVisual={leadingVisual} />
  }

  if (effectiveToolName && pluginForTool(effectiveToolName)?.id === 'messages') {
    return <MessagesActivity toolName={effectiveToolName} details={details} isActive={isActive} leadingVisual={leadingVisual} />
  }
  if (effectiveToolName && pluginForTool(effectiveToolName)?.id === 'gmail') {
    return <GmailActivity toolName={effectiveToolName} details={details} isActive={isActive} leadingVisual={leadingVisual} />
  }
  const webAction = webToolAction(effectiveToolName, details?.arguments)
  if (webAction) {
    const args = asRecord(details?.arguments)
    const query = toStringValue(metadata.query) ?? toStringValue(args?.query)
    const url = toStringValue(args?.url) ?? toStringValue(metadata.url)
    const sources = Array.isArray(metadata.sources) ? toRecordArray(metadata.sources)
      : webAction === 'open_page' && details?.status === 'success' && metadata.url ? [metadata] : []
    return <WebSearchActivity active={isActive} item={{kind: 'work_activity',
      itemId: toStringValue(eventMetadata.call_id) ?? 'web-search', activityKey: 'web_search',
      status: details?.status === 'error' ? 'failed' : details?.status === 'success' ? 'completed' : 'started',
      durationMs: details?.durationMs ?? null, metadata: {}, details: {
        schema_version: 2, action: webAction, query, queries: [], url, pattern: null,
        error: details?.status === 'error'
          ? toStringValue(metadata.summary) ?? toStringValue(details.error) ?? toStringValue(details.summary) ?? toStringValue(metadata.error_message) ?? toStringValue(metadata.error)
          : null,
        sources: sources.flatMap(source => typeof source.url === 'string' ? [{
          url: source.url, title: toStringValue(source.title), published_at: toStringValue(source.published_at), source: toStringValue(source.source),
        }] : []),
      }}} />
  }
  if (['analysis_exec', 'analysis_write'].includes(effectiveToolName?.split('.').pop() ?? '') && !(details?.output && typeof details.output === 'object' && 'indicator_values' in details.output && Array.isArray(details.output.indicator_values))) {
    return <AnalysisActivity details={details} isActive={isActive} leadingVisual={leadingVisual}
      timelineActive={props.timelineActive}
      activityTitle={modelActivityTitle(display, details?.status)} />
  }

  return <GenericToolActivityRow {...props} step={step}/>
})

/** Shared tool row used by both the legacy Thinking block and the ordered run timeline. */
function toolResultData(
  effectiveToolName: string | null, metadata: MetadataValue, reportingCurrency: string | null,
  details: ToolActivityDetails | null, display: ToolDisplayMetadata | null, stepAction: string,
) {
  const summary = toolResultText(details, display)
  const rowLabel = display ? authoredToolLabel(display) : stepAction
  const resultText = summary?.trim() === rowLabel?.trim() ? null : summary
  const toolDisplay = extractToolDisplayData(effectiveToolName, metadata, reportingCurrency ?? '')
  const sources = uniqueStrings(toStringArray(metadata.sources))
  const sourceUris = uniqueStrings(toStringArray(metadata.source_uris))
  const sourceCount = toNumberValue(metadata.source_count) || 0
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
  const ledgerTransactionRows = ledgerTransactionRowsFromMetadata(effectiveToolName, metadata)
  const ledgerAccountRows = ledgerAccountRowsFromMetadata(effectiveToolName, metadata)
  const goalPortfolioRows = goalPortfolioRowsFromMetadata(effectiveToolName, metadata)
  const standardToolTables = standardToolTablesFromMetadata(effectiveToolName, metadata)
  const reasoning = toStringValue(metadata.reasoning) ?? toolDisplay.reasoning
  const artifactRef = display?.artifact_ref ?? null
  const sourceItems = sourceUris.length > 0
    ? sourceUris.map((uri: string) => ({ label: toSourceLabel(uri), href: toSourceHref(uri) }))
    : sources.map((s: string) => ({ label: s, href: undefined as string | undefined }))
  const foundSourcesMatch = stepAction.match(/Found\s+\d+\s+results\s+from\s+(\d+)\s+sources/)
  const synthesizingMatch = stepAction.match(/Synthesizing\s+(\d+)\s+sources/)
  const actionCount = foundSourcesMatch
    ? Number.parseInt(foundSourcesMatch[1], 10)
    : synthesizingMatch
      ? Number.parseInt(synthesizingMatch[1], 10)
      : 0
  const totalSourceCount = actionCount > 0
      ? actionCount
      : sourceCount
  const sourceOverflowCount =
    totalSourceCount > sourceItems.length ? totalSourceCount - sourceItems.length : 0

  const showTickers = tickers.length > 0 && tickerValues.length === 0
  const showIndicators = indicators.length > 0 && indicatorValues.length === 0
  const hasMetadata = Boolean(
    resultText ||
      sourceItems.length ||
      matchedSkills.length ||
      showTickers ||
      showIndicators ||
      tickerValues.length ||
      indicatorValues.length ||
      artifactRef ||
      reasoning ||
      ledgerTransactionRows.length > 0 ||
      ledgerAccountRows.length > 0 ||
      goalPortfolioRows.length > 0 ||
      standardToolTables.length > 0 ||
      details?.artifacts?.length
  )

  return { resultText, sourceItems, matchedSkills, showTickers, showIndicators, tickerValues, indicatorValues, artifactRef, reasoning, ledgerTransactionRows, ledgerAccountRows, goalPortfolioRows, standardToolTables, expenseTableData, tickers, indicators, sourceOverflowCount, hasMetadata }
}

const ToolResultPanel = memo(function ToolResultPanel({ data, details, liveEvidence }: {
  data: ReturnType<typeof toolResultData>
  details: ToolActivityDetails | null
  liveEvidence: MaterializedToolEvidence[]
}) {
  const { resultText, sourceItems, matchedSkills, showTickers, showIndicators, tickerValues, indicatorValues, artifactRef, reasoning, ledgerTransactionRows, ledgerAccountRows, goalPortfolioRows, standardToolTables, expenseTableData, tickers, indicators, sourceOverflowCount } = data
  const hasStructuredPrimaryResult = Boolean(
      tickerValues.length ||
      showTickers ||
      indicatorValues.length ||
      showIndicators ||
      ledgerTransactionRows.length ||
      ledgerAccountRows.length ||
      goalPortfolioRows.length ||
      standardToolTables.length
  )
  const hasPrimaryResult = Boolean(
    resultText || hasStructuredPrimaryResult
  )
  return (
    <>
      {hasPrimaryResult ? (
        <div
          className={`vcw-tool-result-surface${expenseTableData || tickerValues.length || indicatorValues.length || ledgerTransactionRows.length || ledgerAccountRows.length || goalPortfolioRows.length || standardToolTables.length ? ' vcw-tool-result-table-surface' : ''}`}
        >
          {resultText && !hasStructuredPrimaryResult ? (
            <div className="vcw-tool-result-summary whitespace-pre-wrap break-words">
              {resultText}
            </div>
          ) : null}
          {tickerValues.length > 0 ? (
            <div className="vcw-tool-result-content">{renderTickerValuesTable(tickerValues)}</div>
          ) : null}
          {showTickers ? <div className="vcw-tool-result-content">{tickers.join(', ')}</div> : null}
          {indicatorValues.length > 0 ? (
            <div className="vcw-tool-result-content">
              {expenseTableData
                ? renderExpenseTable(expenseTableData)
                : renderIndicatorValuesContent(indicatorValues)}
            </div>
          ) : null}
          {showIndicators ? (
            <div className="vcw-tool-result-content">
              {indicators.map(formatIndicatorLabel).join(', ')}
            </div>
          ) : null}
          {ledgerTransactionRows.length > 0 ? (
            <div className="vcw-tool-result-content">
              {renderLedgerTransactionsTable(ledgerTransactionRows)}
            </div>
          ) : null}
          {ledgerAccountRows.length > 0 ? (
            <div className="vcw-tool-result-content">
              {renderLedgerAccountsTable(ledgerAccountRows)}
            </div>
          ) : null}
          {goalPortfolioRows.length > 0 ? (
            <div className="vcw-tool-result-content">
              {renderGoalPortfolioTable(goalPortfolioRows)}
            </div>
          ) : null}
          {standardToolTables.map((table) => (
            <div key={table.ariaLabel} className="vcw-tool-result-content">
              {renderStandardToolTable(table, liveEvidence)}
            </div>
          ))}
        </div>
      ) : null}
      {details?.artifacts &&
        details.artifacts.length > 0 &&
        renderMetaRow(
          'Artifacts',
          <div className="space-y-1">
            {details.artifacts.map((artifact) => (
              <div key={artifact.artifact_id} className="text-secondary-text">
                {artifact.name}
                <span className="ml-2 text-subtle">{artifact.kind}</span>
              </div>
            ))}
          </div>
        )}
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
                  className="bg-muted hover:bg-surface-pressed text-secondary-text px-2 py-0.5 rounded text-[11px] transition-colors truncate max-w-[200px]"
                >
                  {item.label}
                </a>
              ) : (
                <span key={i} className="bg-muted text-secondary-text px-2 py-0.5 rounded text-[11px]">
                  {item.label}
                </span>
              )
            )}
            {sourceOverflowCount > 0 && (
              <span className="text-subtle text-[11px]">+{sourceOverflowCount}</span>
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
                className="bg-muted text-secondary-text px-2 py-0.5 rounded text-[11px] font-mono tracking-tight"
              >
                {skillId}
              </span>
            ))}
          </div>
        )}
      {artifactRef &&
        renderMetaRow(
          'Result',
          <div className="flex flex-wrap gap-2 items-center">
            <span className="bg-muted text-strong px-2 py-0.5 rounded text-[11px]">
              {artifactRef.summary ?? artifactRef.reference_id}
            </span>
            {artifactRef.fetch_tool_name ? (
              <span className="text-subtle text-[11px]">{artifactRef.fetch_tool_name}</span>
            ) : null}
          </div>
        )}
      {reasoning && renderMetaRow('Reason', <span className="text-muted-foreground">{reasoning}</span>)}
    </>
  )

})

const GenericToolActivityRow = ({
  step,
  toolName: canonicalToolName,
  liveEvidence = EMPTY_TOOL_EVIDENCE,
  isActive = false,
  details: canonicalDetails,
  leadingVisual,
}: {
  step: LogChunk
  toolName?: string
  liveEvidence?: MaterializedToolEvidence[]
  isActive?: boolean
  timelineActive?: boolean
  details?: ToolActivityDetails
  leadingVisual?: ReactNode
}) => {
  const host = useContext(ToolActivityHost)
  const [isExpanded, setIsExpanded] = useState(host.initiallyExpanded)
  const layoutChange = useChatScrollLayoutChange()
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const { currency: reportingCurrency } = useReportingCurrency()

  const eventMetadata = (step.metadata ?? {}) as MetadataValue
  const toolName = canonicalToolName ?? toStringValue(eventMetadata.tool)
  const details = useMemo(() => canonicalDetails ?? legacyToolActivityDetails(step, toolName),
    [canonicalDetails, step, toolName])
  const outputMetadata = asRecord(details?.output)
  const metadata = useMemo(() => mergeToolResultMetadata(eventMetadata, outputMetadata),
    [eventMetadata, outputMetadata])
  const effectiveToolName = canonicalToolName ?? toStringValue(metadata.tool_name) ?? toolName
  const display = useMemo(() => toToolDisplayMetadata(metadata.display), [metadata.display])
  const shouldShimmer =
    isActive &&
    display?.state !== 'error' &&
    !/^(Failed|Question cancelled|Denied|Rejected|Expired)\b/.test(step.action)
  const displayAction = shouldShimmer ? toInProgressAction(step.action) : step.action
  const resultData = useMemo(
    () => toolResultData(effectiveToolName, metadata, reportingCurrency, details, display, step.action),
    [effectiveToolName, metadata, reportingCurrency, details, display, step.action]
  )
  const { hasMetadata } = resultData

  const chevronControl = (
    <motion.span
      aria-hidden="true"
      animate={{ rotate: isExpanded ? 90 : 0 }}
      transition={
        shouldReduceMotion ? { duration: 0 } : { duration: 0.3, ease: [...THINKING_TIMELINE_EASE] }
      }
      className={`self-center text-subtle transition-opacity ${
        isExpanded ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
      }`}
    >
      <ChevronRightIcon className="h-3 w-3" strokeWidth={1.5} />
    </motion.span>
  )
  const phase = details?.status ?? (shouldShimmer ? 'inProgress' : 'unknown')
  const headerAriaLabel = marketActivityLabel(effectiveToolName, details?.arguments ?? metadata.arguments,
    details?.output ?? metadata, phase, modelActivityTitle(display, phase)) ?? (display
    ? authoredToolLabel(display) ?? `${structuredToolVerb(display, shouldShimmer)} ${display.user_facing_name}`
    : displayAction.replace(/^Completed\s+/, `${TOOL_FINISHED_VERB} `))
  const header = (
    <span className="vcw-tool-header-contents">
      {leadingVisual}
      {shouldShimmer ? <Shimmer as="span" className="min-w-0 truncate" cadenced>{headerAriaLabel}</Shimmer>
        : <span className="min-w-0 truncate">{headerAriaLabel}</span>}
      {hasMetadata && chevronControl}
    </span>
  )

  return (
    <>
      {host.direct ? null : hasMetadata ? (
        <div className="vcw-tool-disclosure-header group">
          <button
            type="button"
            onClick={() => {
              layoutChange.beginLayoutChange({
                source: 'tool-row',
                action: isExpanded ? 'collapse' : 'expand',
                targetId: panelId,
                label: headerAriaLabel,
              })
              setIsExpanded((expanded) => !expanded)
            }}
            aria-expanded={isExpanded}
            aria-controls={panelId}
            aria-label={headerAriaLabel}
            className="vcw-tool-row-header"
          />
          <div className="pointer-events-none min-w-0 flex-1" data-work-status-text>
            {header}
          </div>
        </div>
      ) : (
        <div
          className="vestry-type-normal flex items-center justify-between gap-4 text-strong"
          data-work-status-text
        >
          <div className="min-w-0 flex-1">{header}</div>
        </div>
      )}
      {hasMetadata && <ToolResultDisclosure
        id={panelId}
        open={host.direct || isExpanded}
        className="vcw-tool-detail-panel vestry-type-detail"
        finish={layoutChange.finishLayoutChange}
      >
        <ToolResultPanel data={resultData} details={details} liveEvidence={liveEvidence} />
      </ToolResultDisclosure>}
    </>
  )
}

const positiveElapsed = (value: number | null | undefined): number | undefined =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : undefined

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

const liveThinkingDurationMs = (thinkingStartMs: number, nowMs = Date.now()): number => {
  if (!Number.isFinite(thinkingStartMs) || thinkingStartMs < 1_000_000_000_000) return 0
  if (!Number.isFinite(nowMs) || nowMs <= thinkingStartMs) return 0
  return nowMs - thinkingStartMs
}

interface ThinkingBlockProps {
  steps: ThinkingTimelineEvent[]
  runTimeline?: RunTimelineItem[]
  /** Run-local evidence used by commentary markers before the final graph commits. */
  liveEvidence?: MaterializedToolEvidence[]
  messageScopeId?: string
  startTime: number
  isComplete: boolean
  displayPhase?: 'answering' | 'interrupted' | 'verifying'
  keepActionsVisible?: boolean
  /** End-to-end run duration when deltas omit elapsed (common for history). */
  completedDurationMs?: number | null
  /** Rich renderer used by the ordered runtime timeline (permissions, proposals, etc.). */
  renderRunItem?: (
    item: RunActivityItem,
    context: RunTimelineRenderContext
  ) => ReactNode
  /** Keep completed blocks open when they still contain an action the user must take. */
  collapseOnComplete?: boolean
}

const ThinkingBlockComponent = ({
  steps,
  runTimeline = EMPTY_RUN_TIMELINE,
  liveEvidence = EMPTY_TOOL_EVIDENCE,
  messageScopeId = 'thinking',
  startTime,
  isComplete,
  displayPhase,
  keepActionsVisible = false,
  completedDurationMs,
  renderRunItem,
  collapseOnComplete = true,
}: ThinkingBlockProps) => {
  const [elapsed, setElapsed] = useState(() => positiveElapsed(completedDurationMs) ?? 0)
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const items = useMemo(
    () => runTimeline.length > 0 ? runTimeline : runTimelineFromThinkingSteps(steps),
    [runTimeline, steps]
  )
  const working = !isComplete && displayPhase === undefined
  const projection = useMemo(() => projectRunActivities(items, working), [items, working])
  const { visibleItems, workSlices, activeSlice } = projection
  const firstWork = workSlices ? workSlices.findIndex(slice => slice.items.length > 0) : 0
  const hasTimelineContent = workSlices ? firstWork >= 0 : visibleItems.length > 0
  const interrupted = displayPhase === 'interrupted'
  const preparing = working && !hasTimelineContent ? activePreparationLabel(items) : undefined
  const wasLive = useRef(working)
  useEffect(() => {
    if (working) {
      wasLive.current = true
      return
    }
    const recordedDuration = positiveElapsed(completedDurationMs)
      ?? steps.reduce<number | undefined>((longest, step) => {
        const duration = positiveElapsed(step.elapsed_ms)
        return duration === undefined ? longest : Math.max(longest ?? 0, duration)
      }, undefined)
      ?? thinkingDurationMsFromTimestamps(steps, startTime)
      ?? (wasLive.current ? positiveElapsed(liveThinkingDurationMs(startTime)) : undefined)
    wasLive.current = false
    if (recordedDuration !== undefined) setElapsed(recordedDuration)
  }, [working, steps, completedDurationMs, startTime])
  useEffect(() => {
    if (!working || hasTimelineContent || preparing || workSlices) {
      return
    }
    const updateElapsed = () => setElapsed(liveThinkingDurationMs(startTime))
    updateElapsed()
    const timer = window.setInterval(updateElapsed, 1000)
    return () => window.clearInterval(timer)
  }, [working, hasTimelineContent, preparing, startTime, workSlices])
  const elapsedDuration = formatElapsedDuration(elapsed)
  const workingDurationLabel = elapsed < 1_000 ? 'Working' : `Working for ${elapsedDuration}`
  const label = !working
    ? (elapsed > 0 ? `Worked for ${elapsedDuration}` : 'Work details')
    : preparing ?? workingDurationLabel
  const forceInline = working || interrupted || displayPhase === 'verifying' || keepActionsVisible
  const disclosure = useCoordinatedDisclosure({
    autoExpanded: forceInline || (hasTimelineContent && !collapseOnComplete),
    source: 'working',
    targetId: panelId,
    label,
  })
  useLayoutEffect(() => {
    if (forceInline) disclosure.clearClosedUserOverride()
  }, [forceInline, disclosure.clearClosedUserOverride])
  useLayoutEffect(() => {
    if (!hasTimelineContent) disclosure.finishLayoutChange()
  }, [hasTimelineContent, disclosure.finishLayoutChange])

  if (!hasTimelineContent && !workSlices && (displayPhase || (isComplete && elapsed <= 0))) return null

  const timeLabel = (
    <span data-thinking-summary className={working ? `${THINKING_SUMMARY_CLASS} vcw-step-enter` : THINKING_SUMMARY_CLASS}>
      <Shimmer as="span" active={working} fallback={working && !preparing} cadenced>{label}</Shimmer>
    </span>
  )
  const sliceId = (index: number) => index === firstWork ? panelId :
    `${panelId}-${encodeURIComponent(workSlices?.[index].userMessage?.itemId ?? String(index))}`
  const controlledPanels = workSlices
    ? workSlices.flatMap((slice, index) => slice.items.length ? [sliceId(index)] : []).join(' ')
    : panelId
  const heading = !forceInline && hasTimelineContent ? (
    <div className="vcw-completed-turn-header">
      <button
        type="button"
        onClick={disclosure.toggle}
        aria-expanded={disclosure.expanded}
        aria-controls={controlledPanels}
        className="vcw-turn-collapse-toggle"
      >
        {timeLabel}
        <motion.span
          aria-hidden="true"
          animate={{ rotate: disclosure.expanded ? 90 : 0 }}
          transition={
            shouldReduceMotion
              ? { duration: 0 }
              : { duration: 0.3, ease: [...THINKING_TIMELINE_EASE] }
          }
          className="vcw-turn-collapse-chevron"
        >
          <ChevronRightIcon />
        </motion.span>
      </button>
      <div className="vcw-turn-collapse-divider">
        <div />
      </div>
    </div>
  ) : !hasTimelineContent && !workSlices ? timeLabel : null
  const slices = workSlices ?? [{ items: visibleItems, userMessage: undefined }]
  const foregroundSlice = activeSlice != null && activeSlice >= 0 ? activeSlice : slices.length - 1
  return (
    <div className="vestry-chat-working vcw-turn-collapse my-4" data-thinking-panel
      data-work-phase={displayPhase ?? (isComplete ? 'finished' : 'working')}>
      {slices.map((slice, index) => (
        <Fragment key={slice.userMessage ? `after:${slice.userMessage.itemId}` : 'initial'}>
          {slice.userMessage && <SteeringUserMessageBubble item={slice.userMessage} />}
          {index === firstWork && heading}
          {slice.items.length > 0 && (
            <CommentaryDisclosure
              id={sliceId(index)}
              innerClassName={forceInline ? 'vcw-inline-work' : ''}
              open={disclosure.expanded}
              onAnimationComplete={index === firstWork ? disclosure.finishLayoutChange : undefined}
              persistent
            >
              <section
                aria-label={slice.userMessage ? `Work timeline after your message ${index}` : 'Work timeline'}
                className="vcw-turn-expanded-content pr-1"
              >
                <RunActivityTimeline
                  items={items}
                  projection={projection}
                  visibleItems={slice.items}
                  active={working && index === foregroundSlice}
                  messageScopeId={messageScopeId}
                  liveEvidence={liveEvidence}
                  renderItem={renderRunItem ?? ((item, context) =>
                    'step' in item ? (
                      <ToolActivityRow
                        step={item.step}
                        liveEvidence={liveEvidence}
                        isActive={context.isActive}
                        timelineActive={context.timelineActive}
                        toolName={item.kind === 'tool' ? item.toolName : undefined}
                        details={item.kind === 'tool' ? item.details : undefined}
                        leadingVisual={context.leadingVisual}
                      />
                    ) : null)}
                />
              </section>
            </CommentaryDisclosure>
          )}
        </Fragment>
      ))}
    </div>
  )
}

const areThinkingBlockPropsEqual = (prev: ThinkingBlockProps, next: ThinkingBlockProps): boolean =>
  prev.steps === next.steps &&
  prev.runTimeline === next.runTimeline &&
  prev.liveEvidence === next.liveEvidence &&
  prev.messageScopeId === next.messageScopeId &&
  prev.startTime === next.startTime &&
  prev.isComplete === next.isComplete &&
  prev.displayPhase === next.displayPhase &&
  prev.keepActionsVisible === next.keepActionsVisible &&
  prev.completedDurationMs === next.completedDurationMs &&
  prev.renderRunItem === next.renderRunItem &&
  prev.collapseOnComplete === next.collapseOnComplete

export const ThinkingBlock = memo(ThinkingBlockComponent, areThinkingBlockPropsEqual)
ThinkingBlock.displayName = 'ThinkingBlock'
