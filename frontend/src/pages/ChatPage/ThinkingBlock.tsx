import { Shimmer } from '@/components/ai-elements/shimmer'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import type { MaterializedToolEvidence } from '@/shared/api/attribution'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import type { LogChunk, NormalizedToolDisplay, UsageSummary } from '@/shared/api/streaming'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useChatScrollLayoutChange } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import {
  RunActivityTimeline,
  type RunTimelineRenderContext,
  hasActiveRunTimelineCandidate,
} from './RunActivityTimeline'
import { formatRunCostSummary, resolveLlmPricingTier } from './chatStreamUtils'
import type {
  ReasoningDeltaEvent,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolActivityDetails,
  WorkActivityItem,
} from './types'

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
  role: string | null
  balance: number | string | null
  currency: string | null
  lastActivityDate: string | null
}

type ToolSearchDisplayRow = {
  toolRef: string
  name: string
  namespace: string | null
  permission: string | null
  readiness: string | null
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
  format?: 'money' | 'state' | 'percent'
  href?: string
}

type StandardToolTableData = {
  ariaLabel: string
  columns: Array<{ key: string; label: string; align?: 'left' | 'right' }>
  rows: Array<{ key: string; cells: Record<string, StandardToolTableCell> }>
}

type ToolDisplayMetadata = NormalizedToolDisplay

const toStringValue = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value : null

const toNumberValue = (value: unknown): number | null => {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value !== 'string' || !/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value.trim())) {
    return null
  }
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

const formatWebSearchDate = (value: unknown): string | null => {
  const date = toStringValue(value)
  return date && /^\d{4}-\d{2}-\d{2}(?:T|$)/.test(date) ? date.slice(0, 10) : date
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

const renderStandardToolTable = (table: StandardToolTableData): ReactNode => (
  <VestryDataTable aria-label={table.ariaLabel} className="min-w-[640px]">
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
      {table.rows.map((row) => (
        <tr key={row.key}>
          {table.columns.map((column, index) => {
            const cell = row.cells[column.key] ?? { value: null }
            const className = `${column.align === 'right' ? 'text-right tabular-nums' : ''}${
              index > 0 && cell.format !== 'money' ? ' text-zinc-500' : ''
            }`.trim()
            const content =
              cell.format === 'money'
                ? renderExpenseAmount(cell.value, cell.currency)
                : cell.format === 'state'
                  ? formatResultState(toStringValue(cell.value))
                  : cell.format === 'percent' && typeof cell.value === 'number'
                    ? formatPercentValue(cell.value)
                    : (cell.value ?? '—')
            const linkedContent = cell.href ? (
              <a
                key={`link-${column.key}`}
                href={cell.href}
                target="_blank"
                rel="noopener noreferrer"
                className="underline decoration-zinc-300 underline-offset-2 hover:text-zinc-800"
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
        <tr className="text-left text-zinc-500">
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
              <td className="text-zinc-500">{row.dateRange ?? data.totalDateRange ?? '—'}</td>
            ) : null}
            <td className="text-right tabular-nums">
              {renderExpenseAmount(row.amount, row.currency ?? data.totalCurrency)}
            </td>
            <td className="text-right tabular-nums text-zinc-500">
              {formatExpenseShare(row.share)}
            </td>
          </tr>
        ))}
        {data.total != null ? (
          <tr>
            <th scope="row" className="text-zinc-800">
              Total expense
            </th>
            {showDateRange ? <td className="text-zinc-500">{data.totalDateRange ?? '—'}</td> : null}
            <td className="text-right font-medium tabular-nums text-zinc-800">
              {renderExpenseAmount(data.total, data.totalCurrency)}
            </td>
            <td className="text-right tabular-nums text-zinc-500">100%</td>
          </tr>
        ) : null}
      </tbody>
    </VestryDataTable>
  )
}

const renderFormulaResultsTable = (items: IndicatorValueItem[]): ReactNode => (
  <VestryDataTable aria-label="Formula results">
    <colgroup>
      <col className="w-[58%]" />
      <col className="w-[42%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Result</th>
        <th scope="col" className="text-right">
          Value
        </th>
      </tr>
    </thead>
    <tbody>
      {items.map((item, index) => (
        <tr key={`${index}-${item.indicator}`}>
          <th scope="row">{formatIndicatorLabel(item.indicator)}</th>
          <td className="text-right tabular-nums text-zinc-700">{indicatorValueToText(item)}</td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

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
          <td className="whitespace-nowrap text-zinc-400">{row.date}</td>
          <th scope="row" className="truncate" title={row.description}>
            {row.description}
          </th>
          <td className="truncate text-zinc-500" title={row.category ?? undefined}>
            {row.category ?? '—'}
          </td>
          <td className="truncate text-zinc-500" title={row.account ?? undefined}>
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
        role: toStringValue(account.account_role),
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
      <col className="w-[30%]" />
      <col className="w-[18%]" />
      <col className="w-[18%]" />
      <col className="w-[18%]" />
      <col className="w-[16%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Account</th>
        <th scope="col">Type</th>
        <th scope="col">Role</th>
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
          <td className="text-zinc-500">{formatResultState(row.type)}</td>
          <td className="text-zinc-500">{formatResultState(row.role)}</td>
          <td className="whitespace-nowrap text-zinc-400">{row.lastActivityDate ?? '—'}</td>
          <td className="whitespace-nowrap text-right tabular-nums">
            {renderExpenseAmount(row.balance, row.currency)}
          </td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

const clarificationTablesFromMetadata = (metadata: MetadataValue): StandardToolTableData[] => {
  const argumentsRecord = asRecord(metadata.arguments)
  const questions = toRecordArray(metadata.questions ?? argumentsRecord?.questions)
  const answerRecords = toRecordArray(metadata.answer_records)
  const answersById = asRecord(metadata.answers_by_id) ?? asRecord(argumentsRecord?.answers) ?? {}
  const answersByQuestion = asRecord(metadata.answers) ?? asRecord(argumentsRecord?.answers) ?? {}
  const questionsById = new Map(
    questions.flatMap((question) => {
      const questionId = toStringValue(question.question_id)
      return questionId ? [[questionId, question] as const] : []
    })
  )
  const sourceRows = answerRecords.length > 0 ? answerRecords : questions
  const rows = sourceRows.flatMap((record, index) => {
    const questionId = toStringValue(record.question_id)
    const questionDefinition = (questionId ? questionsById.get(questionId) : null) ?? record
    const question = toStringValue(record.question) ?? toStringValue(questionDefinition.question)
    if (!question) return []
    const answer =
      toStringValue(record.answer) ??
      (questionId ? toStringValue(answersById[questionId]) : null) ??
      toStringValue(answersByQuestion[question])
    const skipped = record.skipped === true
    return [
      {
        key: questionId ?? `${index}-${question}`,
        cells: {
          question: { value: question },
          answer: { value: answer ?? '—' },
          topic: { value: toStringValue(questionDefinition.header) },
          status: {
            value: skipped ? 'Skipped' : answer ? 'Answered' : 'Awaiting answer',
            format: 'state' as const,
          },
        },
      },
    ]
  })
  if (rows.length === 0) return []
  return [
    {
      ariaLabel: 'Clarification answers',
      columns: [
        { key: 'question', label: 'Question' },
        { key: 'answer', label: 'Answer' },
        { key: 'topic', label: 'Topic' },
        { key: 'status', label: 'Status' },
      ],
      rows,
    },
  ]
}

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

  if (name === 'ask_user_question') {
    return clarificationTablesFromMetadata(metadata)
  }

  if (name === 'bookkeeping_suggest_defaults') {
    return bookkeepingTablesFromMetadata(metadata)
  }

  if (name === 'web_search') {
    const rows = toRecordArray(metadata.sources).flatMap((source, index) => {
      const title = toStringValue(source.title)
      const url = toStringValue(source.url)
      if (!title || !url) return []
      return [
        {
          key: `${index}-${url}`,
          cells: {
            title: { value: title, href: toSourceHref(url) },
            date: textCell(formatWebSearchDate(source.published_at)),
            source: textCell(toStringValue(source.source) ?? toSourceLabel(url)),
            link: { value: 'Open result', href: toSourceHref(url) },
          },
        },
      ]
    })
    if (rows.length === 0) return []
    return [
      {
        ariaLabel: 'Web search',
        columns: [
          { key: 'title', label: 'Title' },
          { key: 'date', label: 'Date' },
          { key: 'source', label: 'Source' },
          { key: 'link', label: 'URL' },
        ],
        rows,
      },
    ]
  }

  if (name === 'Skill') {
    const skillId = toStringValue(metadata.skill_id)
    if (!skillId) return []
    const resource = toStringValue(metadata.resource)
    const availableResources = toStringArray(metadata.available_resources)
    return [
      {
        ariaLabel: 'Loaded skill',
        columns: [
          { key: 'capability', label: 'Capability' },
          { key: 'resource', label: 'Resource' },
          { key: 'version', label: 'Version' },
          { key: 'status', label: 'Status' },
        ],
        rows: [
          {
            key: `${skillId}-${resource ?? 'entrypoint'}`,
            cells: {
              capability: textCell(toStringValue(metadata.display_name) ?? skillId),
              resource: textCell(
                resource ??
                  (availableResources.length > 0
                    ? `${availableResources.length} companion resources`
                    : 'Entry point')
              ),
              version: textCell(metadata.version ?? '—'),
              status: textCell(metadata.already_active === true ? 'Already active' : 'Loaded'),
            },
          },
        ],
      },
    ]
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
        rows: cards.map((card, index) => {
          const forecast = asRecord(card.forecast)
          const pending = asRecord(card.pending_statement)
          const cycleStart = toStringValue(forecast?.cycle_start)
          const cycleEnd = toStringValue(forecast?.cycle_end)
          return {
            key: toStringValue(card.account_id) ?? `card-${index}`,
            cells: {
              account: textCell(card.account_name),
              cycle: textCell(cycleStart && cycleEnd ? `${cycleStart} to ${cycleEnd}` : cycleEnd),
              due: textCell(pending?.due_date ?? forecast?.due_date),
              statement: money(
                pending?.statement_balance ?? forecast?.statement_amount,
                card.currency
              ),
              remaining: money(pending?.remaining_due, card.currency),
            },
          }
        }),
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

  if (name === 'scoring_anomaly_detection') {
    const anomalies = toRecordArray(metadata.anomalies)
    if (anomalies.length === 0) return []
    return [
      {
        ariaLabel: 'Spending anomalies',
        columns: [
          { key: 'period', label: 'Period' },
          { key: 'value', label: 'Value', align: 'right' },
          { key: 'score', label: 'Z-score', align: 'right' },
        ],
        rows: anomalies.map((anomaly, index) => ({
          key: toStringValue(anomaly.label) ?? `anomaly-${index}`,
          cells: {
            period: textCell(anomaly.label),
            value: money(anomaly.value, metadata.reporting_currency),
            score: textCell(anomaly.zscore),
          },
        })),
      },
    ]
  }

  if (name === 'travel_budget_builder') {
    const scenarios = toRecordArray(metadata.scenarios)
    if (scenarios.length === 0) return []
    return [
      {
        ariaLabel: 'Travel budgets',
        columns: [
          { key: 'scenario', label: 'Scenario' },
          { key: 'subtotal', label: 'Subtotal', align: 'right' },
          { key: 'contingency', label: 'Contingency', align: 'right' },
          { key: 'total', label: 'Trip total', align: 'right' },
          { key: 'remaining', label: 'Remaining', align: 'right' },
        ],
        rows: scenarios.map((scenario, index) => ({
          key: toStringValue(scenario.scenario_name) ?? `travel-budget-${index}`,
          cells: {
            scenario: textCell(scenario.scenario_name),
            subtotal: money(scenario.subtotal_before_contingency, scenario.currency),
            contingency: money(scenario.contingency, scenario.currency),
            total: money(scenario.trip_total, scenario.currency),
            remaining: money(scenario.remaining_to_pay, scenario.currency),
          },
        })),
      },
    ]
  }

  if (name === 'travel_scenario_compare') {
    const scenarios = toRecordArray(metadata.scenarios)
    if (scenarios.length === 0) return []
    return [
      {
        ariaLabel: 'Travel scenarios',
        columns: [
          { key: 'scenario', label: 'Scenario' },
          { key: 'total', label: 'Trip total', align: 'right' },
          { key: 'recovery', label: 'Recovery' },
          { key: 'assetShare', label: 'Liquid asset share', align: 'right' },
          { key: 'threshold', label: 'Within threshold' },
        ],
        rows: scenarios.map((scenario, index) => ({
          key: toStringValue(scenario.name) ?? `travel-scenario-${index}`,
          cells: {
            scenario: textCell(scenario.name),
            total: money(scenario.trip_total, metadata.currency),
            recovery: textCell(
              toNumberValue(scenario.recovery_months) != null
                ? `${scenario.recovery_months} months`
                : null
            ),
            assetShare: {
              value:
                toNumberValue(scenario.spend_to_liquid_assets_ratio) != null
                  ? (toNumberValue(scenario.spend_to_liquid_assets_ratio) ?? 0) * 100
                  : null,
              format: 'percent',
            },
            threshold: textCell(scenario.is_within_threshold === true ? 'Yes' : 'No'),
          },
        })),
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

const webSearchTablesFromDetails = (
  details: WorkActivityItem['details']
): StandardToolTableData[] => {
  if (!details || details.sources.length === 0) return []
  const rows = details.sources.map((source, index) => ({
    key: `${index}-${source.url}`,
    cells: {
      title: {
        value: source.title ?? 'Untitled result',
        href: toSourceHref(source.url),
      },
      date: { value: formatWebSearchDate(source.published_at) },
      source: { value: source.source ?? toSourceLabel(source.url) },
      link: { value: 'Open result', href: toSourceHref(source.url) },
    },
  }))
  return [
    {
      ariaLabel: 'Web search',
      columns: [
        { key: 'title', label: 'Title' },
        { key: 'date', label: 'Date' },
        { key: 'source', label: 'Source' },
        { key: 'link', label: 'URL' },
      ],
      rows,
    },
  ]
}

const toolSearchRowsFromMetadata = (
  toolName: string | null,
  metadata: MetadataValue
): ToolSearchDisplayRow[] => {
  if (toolName?.split('.').pop() !== 'tool_search' || !Array.isArray(metadata.results)) return []
  return metadata.results.flatMap((value) => {
    const result = asRecord(value)
    const toolRef = toStringValue(result?.tool_ref)
    const name = toStringValue(result?.name)
    if (!result || !toolRef || !name) return []
    return [
      {
        toolRef,
        name,
        namespace: toStringValue(result.namespace),
        permission: toStringValue(result.permission_class),
        readiness: toStringValue(result.readiness),
      },
    ]
  })
}

const renderToolSearchTable = (rows: ToolSearchDisplayRow[]): ReactNode => (
  <VestryDataTable aria-label="Callable capabilities">
    <colgroup>
      <col className="w-[42%]" />
      <col className="w-[22%]" />
      <col className="w-[20%]" />
      <col className="w-[16%]" />
    </colgroup>
    <thead>
      <tr>
        <th scope="col">Capability</th>
        <th scope="col">Namespace</th>
        <th scope="col">Permission</th>
        <th scope="col">Status</th>
      </tr>
    </thead>
    <tbody>
      {rows.map((row) => (
        <tr key={row.toolRef}>
          <th scope="row">{formatIndicatorLabel(row.name)}</th>
          <td className="text-zinc-500">{formatResultState(row.namespace)}</td>
          <td className="text-zinc-500">{formatResultState(row.permission)}</td>
          <td className="text-zinc-500">{formatResultState(row.readiness)}</td>
        </tr>
      ))}
    </tbody>
  </VestryDataTable>
)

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
          <td className="text-zinc-500">{formatResultState(row.lifecycle)}</td>
          <td className="text-zinc-500">{formatResultState(row.health)}</td>
          <td className="text-zinc-500">{formatResultState(row.priority)}</td>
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
                <td className="align-top text-zinc-400" rowSpan={group.rows.length}>
                  {group.key
                    ? indicatorGroupHeading(group.key).replace(/^./, (c) => c.toUpperCase())
                    : '—'}
                </td>
              ) : null}
              <th scope="row">{formatIndicatorLabel(item.indicator)}</th>
              <td className="text-right tabular-nums text-zinc-700">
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
                ? 'text-zinc-400'
                : item.change_percent >= 0
                  ? 'text-emerald-600'
                  : 'text-rose-600'
            }`}
          >
            {item.change_percent == null ? '—' : formatPercentValue(item.change_percent)}
          </td>
          <td className="truncate text-zinc-500" title={item.source ?? undefined}>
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

const formatFormulaResultValue = (
  computed: string,
  unit: string | null,
  currency: string | null,
  perUnit: string | null
): string => {
  const numericValue = Number(computed)
  const formattedValue = Number.isFinite(numericValue)
    ? formatNumber(numericValue, { maximumFractionDigits: Math.abs(numericValue) < 1 ? 4 : 2 })
    : computed

  if (unit === 'currency') {
    const amount = currency ? `${currency} ${formattedValue}` : formattedValue
    return perUnit ? `${amount} / ${perUnit}` : amount
  }
  if (unit === 'percentage') return `${formattedValue}%`
  if (unit === 'month') return `${formattedValue} ${numericValue === 1 ? 'month' : 'months'}`
  if (unit === 'day') return `${formattedValue} ${numericValue === 1 ? 'day' : 'days'}`
  return formattedValue
}

const extractToolDisplayData = (
  toolName: string | null,
  meta: MetadataValue,
  reportingCurrency: string
): ToolDisplayData => {
  const out: ToolDisplayData = { indicatorValues: [], tickerValues: [], reasoning: null }
  if (!toolName) return out
  const prefix = toolName.split('.').pop() ?? toolName

  const pushNum = (
    obj: Record<string, unknown>,
    key: string,
    label: string,
    fmt: (v: number) => string
  ) => {
    const v = toNumberValue(obj[key])
    if (v != null) {
      out.indicatorValues.push({ indicator: label, value: fmt(v) })
    }
  }

  const pushMoney = (
    obj: Record<string, unknown>,
    key: string,
    label: string,
    currency: string
  ) => {
    const value = toNumberValue(obj[key])
    if (value != null) {
      out.indicatorValues.push({ indicator: label, value, currency })
    }
  }

  const fmtRunwayMo = (v: number) => `${formatNumber(v, { maximumFractionDigits: 1 })} months`

  const pushRunway = (
    obj: Record<string, unknown>,
    monthsKey: string,
    stateKey: string,
    label: string,
    horizonKey = 'projection_horizon_months'
  ) => {
    const state = obj[stateKey]
    if (state === 'not_depleting') {
      out.indicatorValues.push({ indicator: label, value: 'not depleting' })
      return
    }
    if (state === 'beyond_horizon') {
      const horizon = obj[horizonKey]
      const value =
        typeof horizon === 'number' && Number.isFinite(horizon)
          ? `more than ${formatNumber(horizon, { maximumFractionDigits: 0 })} months`
          : 'beyond projection horizon'
      out.indicatorValues.push({ indicator: label, value })
      return
    }
    pushNum(obj, monthsKey, label, fmtRunwayMo)
  }

  // ── quant_get_balance ──
  if (prefix === 'quant_get_balance') {
    const b = asRecord(meta.balance)
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : reportingCurrency
      pushMoney(b, 'net_worth', 'Net Worth', cur)
      pushMoney(b, 'liquid_assets', 'Liquid Assets', cur)
      pushMoney(b, 'total_assets', 'Total Assets', cur)
      pushMoney(b, 'total_liabilities', 'Liabilities', cur)
    }
  }

  // ── quant_get_income ──
  if (prefix === 'quant_get_income') {
    const b = asRecord(meta.income_breakdown)
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : reportingCurrency
      const period = typeof b.period === 'string' ? b.period : ''
      pushMoney(b, 'total_income', `Total Income${period ? ` (${period})` : ''}`, cur)
      const sources = Array.isArray(b.sources) ? b.sources : []
      for (const src of sources.slice(0, 5)) {
        const s = asRecord(src)
        const amount = toNumberValue(s?.amount)
        if (s && typeof s.name === 'string' && amount != null) {
          out.indicatorValues.push({ indicator: s.name, value: amount, currency: cur })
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
      const totalValue = toNumberValue(b.total_expense)
      if (totalValue != null) {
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
        const amount = toNumberValue(c?.amount)
        if (c && typeof c.name === 'string' && amount != null) {
          out.indicatorValues.push({
            indicator: c.name,
            value: amount,
            currency: cur,
            group: 'expense_category',
            metadata: expenseMetadata,
          })
          const percentage = toNumberValue(c.percentage)
          if (percentage != null) {
            out.indicatorValues.push({
              indicator: `Expense Share: ${c.name}`,
              value: percentage,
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
    for (const item of (cf as unknown[]).slice(-6)) {
      const e = asRecord(item)
      if (e) {
        const p = typeof e.period === 'string' ? e.period.slice(0, 7) : ''
        if (!p) continue
        for (const [key, label] of [
          ['income', 'Income'],
          ['expense', 'Expense'],
          ['net', 'Net'],
        ] as const) {
          const value = toNumberValue(e[key])
          if (value != null) {
            out.indicatorValues.push({
              indicator: label,
              value,
              currency: reportingCurrency,
              group: p,
            })
          }
        }
      }
    }
  }

  // ── quant_get_budget_diagnostics ──
  if (prefix === 'quant_get_budget_diagnostics') {
    const diagnostics = asRecord(meta.budget_diagnostics)
    const currency = toStringValue(diagnostics?.currency) ?? reportingCurrency
    for (const category of toRecordArray(diagnostics?.categories)) {
      const label = toStringValue(category.category)
      if (!label) continue
      const group = toStringValue(category.category_type) ?? 'category'
      const average = toNumberValue(category.average)
      if (average != null) {
        out.indicatorValues.push({ indicator: `${label} average`, value: average, currency, group })
      }
      const reserve = toNumberValue(category.reserve_hint)
      if (reserve != null) {
        out.indicatorValues.push({
          indicator: `${label} reserve`,
          value: reserve,
          currency,
          group,
        })
      }
    }
  }

  // ── quant_account_snapshot ──
  if (prefix === 'quant_account_snapshot') {
    const account = asRecord(meta.account)
    if (account) {
      const currency = toStringValue(account.currency_code) ?? reportingCurrency
      pushMoney(
        account,
        'current_balance',
        toStringValue(account.name) ?? 'Current Balance',
        currency
      )
      const type = toStringValue(account.type)
      if (type)
        out.indicatorValues.push({ indicator: 'Account Type', value: formatResultState(type) })
      const activity = toStringValue(account.last_activity_date)
      if (activity) out.indicatorValues.push({ indicator: 'Last Activity', value: activity })
    }
  }

  // ── normalized drawdown tools ──
  if (prefix === 'quant_analyze_drawdown' || prefix === 'risk_analyze_drawdown') {
    const currency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    pushMoney(meta, 'current_net_worth', 'Current Net Worth', currency)
    pushMoney(meta, 'peak_to_trough_loss_amount', 'Peak-To-Trough Loss', currency)
    pushMoney(meta, 'worst_month_loss_amount', 'Worst Month Loss', currency)
    pushMoney(meta, 'liquid_assets_at_trough', 'Liquid Assets At Trough', currency)
    const formatRatio = (value: number) => formatPercentValue(value * 100)
    pushNum(meta, 'peak_to_trough_loss_pct', 'Peak-To-Trough Loss', formatRatio)
    pushNum(meta, 'worst_month_return_pct', 'Worst Month Return', formatRatio)
    pushNum(meta, 'months_to_recover', 'Recovery', fmtRunwayMo)
  }

  if (prefix === 'cashflow_simulate_life_event') {
    const currency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    const eventType = toStringValue(meta.event_type)
    if (eventType)
      out.indicatorValues.push({ indicator: 'Event', value: formatResultState(eventType) })
    pushRunway(meta, 'runway_before', 'runway_before_state', 'Runway Before')
    pushRunway(meta, 'runway_after', 'runway_after_state', 'Runway After')
    pushMoney(meta, 'monthly_impact', 'Monthly Impact', currency)
    pushNum(meta, 'recovery_months', 'Recovery', fmtRunwayMo)
    const statusChange = toStringValue(meta.status_change)
    if (statusChange) out.indicatorValues.push({ indicator: 'Status Change', value: statusChange })
  }

  if (prefix === 'cashflow_bankruptcy_prob') {
    const currency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    pushNum(meta, 'bankruptcy_probability', 'Bankruptcy Probability', (value) =>
      formatPercentValue(value * 100)
    )
    pushMoney(meta, 'median_final_assets', 'Median Final Assets', currency)
    pushMoney(meta, 'percentile_5', '5th Percentile', currency)
    pushMoney(meta, 'percentile_95', '95th Percentile', currency)
    pushNum(meta, 'num_simulations', 'Simulations', (value) => formatNumber(value))
  }

  if (prefix === 'risk_portfolio_analysis') {
    const formatRatio = (value: number) => formatPercentValue(value * 100)
    pushNum(meta, 'cvar_95', 'CVaR 95', formatRatio)
    pushNum(meta, 'var_95', 'VaR 95', formatRatio)
    pushNum(meta, 'max_drawdown', 'Maximum Drawdown', formatRatio)
    pushNum(meta, 'volatility', 'Annualized Volatility', formatRatio)
    pushNum(meta, 'sharpe_ratio', 'Sharpe Ratio', (value) =>
      formatNumber(value, { maximumFractionDigits: 2 })
    )
  }

  if (prefix === 'risk_optimize_allocation') {
    for (const [group, values] of [
      ['current_allocation', asRecord(meta.current_allocation)],
      ['recommended_allocation', asRecord(meta.recommended_allocation)],
    ] as const) {
      if (!values) continue
      for (const [ticker, rawValue] of Object.entries(values)) {
        const value = toNumberValue(rawValue)
        if (value != null) {
          out.indicatorValues.push({
            indicator: ticker,
            value: formatPercentValue(value * 100),
            group,
          })
        }
      }
    }
  }

  if (prefix === 'risk_stress_test') {
    const formatRatio = (value: number) => formatPercentValue(value * 100)
    const scenario = toStringValue(meta.scenario)
    if (scenario)
      out.indicatorValues.push({ indicator: 'Scenario', value: formatResultState(scenario) })
    pushNum(meta, 'portfolio_return', 'Portfolio Return', formatRatio)
    pushNum(meta, 'max_drawdown', 'Maximum Drawdown', formatRatio)
    pushNum(meta, 'worst_month_return', 'Worst Month Return', formatRatio)
    pushNum(meta, 'recovery_months', 'Recovery', fmtRunwayMo)
  }

  if (prefix === 'valuation_debt_score') {
    const currency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    pushMoney(meta, 'monthly_mortgage_payment', 'Monthly Mortgage Payment', currency)
    pushMoney(meta, 'total_debt_service', 'Total Debt Service', currency)
    pushNum(meta, 'dscr', 'Debt Service Coverage Ratio', (value) =>
      formatNumber(value, { maximumFractionDigits: 2 })
    )
    pushNum(meta, 'quality_score', 'Debt Quality Score', (value) =>
      formatNumber(value, { maximumFractionDigits: 1 })
    )
  }

  if (prefix === 'travel_recovery_plan') {
    const recovery = asRecord(meta.recovery)
    const currency = toStringValue(meta.currency) ?? reportingCurrency
    if (recovery) {
      pushMoney(recovery, 'cash_recovery_gap', 'Cash Recovery Gap', currency)
      pushMoney(recovery, 'monthly_recovery_capacity', 'Monthly Recovery Capacity', currency)
      pushMoney(
        recovery,
        'recommended_monthly_recovery_amount',
        'Recommended Monthly Recovery',
        currency
      )
      pushNum(recovery, 'cash_recovery_months', 'Cash Recovery', fmtRunwayMo)
      pushNum(recovery, 'debt_payoff_months', 'Debt Payoff', fmtRunwayMo)
      pushNum(recovery, 'overall_recovery_months', 'Overall Recovery', fmtRunwayMo)
    }
  }

  // ── valuation_prepay_vs_invest ──
  if (prefix === 'valuation_prepay_vs_invest') {
    const currency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    pushMoney(meta, 'prepay_npv', 'Prepay NPV', currency)
    pushMoney(meta, 'invest_npv', 'Invest NPV', currency)
    pushMoney(meta, 'net_benefit_invest_over_prepay', 'Net Benefit', currency)
    pushMoney(meta, 'investment_final_value', 'Investment Final Value', currency)
    pushNum(meta, 'prepay_irr_percent', 'Prepay IRR', formatPercentValue)
    pushNum(meta, 'invest_irr_percent', 'Invest IRR', formatPercentValue)
    const recommendation = toStringValue(meta.recommendation)
    if (recommendation) {
      out.indicatorValues.push({
        indicator: 'Recommendation',
        value: formatResultState(recommendation),
      })
    }
  }

  // ── scoring_burn_stats ──
  if (prefix === 'scoring_burn_stats') {
    const currency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    pushMoney(meta, 'mean', 'Mean Burn', currency)
    pushMoney(meta, 'median', 'Median Burn', currency)
    pushMoney(meta, 'std', 'Standard Deviation', currency)
    pushMoney(meta, 'mad', 'Median Absolute Deviation', currency)
    const volatility = toStringValue(meta.volatility)
    if (volatility) out.indicatorValues.push({ indicator: 'Volatility', value: volatility })
    for (const observation of toRecordArray(meta.observations)) {
      const period = toStringValue(observation.period)
      const burn = toNumberValue(observation.burn)
      if (period && burn != null) {
        out.indicatorValues.push({
          indicator: period,
          value: burn,
          currency,
          group: 'monthly_burn',
        })
      }
    }
  }

  // ── quant_eval_formula — publish only named, user-facing results ──
  if (prefix === 'quant_eval_formula') {
    const results = Array.isArray(meta.results) ? meta.results : []
    for (const [index, value] of results.entries()) {
      const result = asRecord(value)
      if (!result) continue
      const label = toStringValue(result.label) ?? `Calculation ${index + 1}`
      if (result.ok === true) {
        const computed = toStringValue(result.computed)
        if (!computed) continue
        out.indicatorValues.push({
          indicator: label,
          value: formatFormulaResultValue(
            computed,
            toStringValue(result.unit),
            toStringValue(result.currency),
            toStringValue(result.per_unit)
          ),
        })
      } else if (result.ok === false) {
        out.indicatorValues.push({ indicator: label, value: 'Could not calculate' })
      }
    }
  }

  // ── quant_deep_scan — summary metrics + health status ──
  if (prefix === 'quant_deep_scan') {
    // `summary` is a lightweight extract that survives _HEAVY_KEYS stripping
    const s = asRecord(meta.summary)
    if (s) {
      const currency =
        toStringValue(s.reporting_currency) ??
        toStringValue(meta.reporting_currency) ??
        reportingCurrency
      pushMoney(s, 'net_worth', 'Net Worth', currency)
      pushMoney(s, 'total_assets', 'Total Assets', currency)
      pushMoney(s, 'total_liabilities', 'Liabilities', currency)
      pushMoney(s, 'avg_burn', 'Avg Burn', currency)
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
      const runwayState =
        typeof s.net_burn_runway_state === 'string' ? s.net_burn_runway_state : null
      if (runwayState === 'not_depleting') {
        out.indicatorValues.push({ indicator: 'Net-Burn Runway', value: 'not depleting' })
      } else if (runwayState === 'beyond_horizon') {
        out.indicatorValues.push({
          indicator: 'Net-Burn Runway',
          value: 'beyond projection horizon',
        })
      } else if (mo != null && Number.isFinite(mo)) {
        out.indicatorValues.push({
          indicator: 'Net-Burn Runway',
          value: `${formatNumber(mo, { maximumFractionDigits: 0 })} months`,
        })
      }
      const runwayStatus =
        typeof s.net_burn_runway_status === 'string' ? s.net_burn_runway_status : s.runway_status
      if (typeof runwayStatus === 'string') {
        out.indicatorValues.push({ indicator: 'Net-Burn Status', value: runwayStatus })
      }
      const savingsRate = s.savings_rate_percent
      if (typeof savingsRate === 'number' && Number.isFinite(savingsRate)) {
        out.indicatorValues.push({
          indicator: 'Savings Rate',
          value: `${formatNumber(savingsRate, { maximumFractionDigits: 1 })}%`,
        })
      }
      pushMoney(s, 'shock_net', 'Shock Net', currency)
      if (typeof s.recovery_months === 'number' && (s.recovery_months as number) > 0) {
        out.indicatorValues.push({
          indicator: 'Recovery',
          value: `${s.recovery_months} months`,
        })
      }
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
      pushRunway(
        sim,
        'emergency_coverage_post_months',
        'emergency_coverage_post_state',
        'Zero-Income Coverage After Spend'
      )
      pushRunway(
        sim,
        'net_burn_runway_post_months',
        'net_burn_runway_post_state',
        'Net-Burn Runway After Spend'
      )
      pushNum(sim, 'recovery_months_to_restore_spend', 'Recovery To Restore Spend', fmtRunwayMo)
    }
  }

  // ── cashflow_project_runway ──
  if (prefix === 'cashflow_project_runway') {
    if (typeof meta.status === 'string') {
      out.indicatorValues.push({ indicator: 'Status', value: formatResultState(meta.status) })
    }
    pushRunway(meta, 'base_scenario_months', 'base_scenario_state', 'Income-Stable Runway')
    pushRunway(meta, 'optimistic_scenario_months', 'optimistic_scenario_state', 'Optimistic Runway')
    pushRunway(
      meta,
      'pessimistic_scenario_months',
      'pessimistic_scenario_state',
      'Pessimistic Runway'
    )
    const inputSnapshot = asRecord(meta.input_snapshot)
    const runwayCurrency = toStringValue(meta.reporting_currency) ?? reportingCurrency
    const pushRunwayInput = (key: string, label: string) => {
      const input = asRecord(inputSnapshot?.[key])
      if (!input) return
      const value = toNumberValue(input.value)
      if (value == null) return
      out.indicatorValues.push({ indicator: label, value, currency: runwayCurrency })
    }
    pushRunwayInput('liquid_assets', 'Liquid Assets')
    pushRunwayInput('monthly_income', 'Monthly Income')
    pushRunwayInput('monthly_expense', 'Monthly Expense')
    pushRunwayInput('monthly_net_burn', 'Monthly Net Burn')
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

  // ── Scout tools + market_snapshot: extracted_price + market_data → ticker_values ──
  if (
    prefix === 'market_snapshot' ||
    prefix === 'market_quote_history' ||
    prefix.startsWith('scout_')
  ) {
    const scoutPriceCurrency =
      typeof meta.price_currency === 'string' ? meta.price_currency.trim().toUpperCase() : ''
    // extracted_price → single indicator
    const ep = meta.extracted_price
    if (typeof ep === 'number' && Number.isFinite(ep) && scoutPriceCurrency) {
      out.indicatorValues.push({
        indicator: 'Extracted Price',
        value: `${scoutPriceCurrency} ${formatNumber(ep, { maximumFractionDigits: 0 })}`,
      })
    }
    // price_breakdown → indicators
    const pb = asRecord(meta.price_breakdown)
    if (pb && scoutPriceCurrency) {
      for (const [label, amount] of Object.entries(pb)) {
        if (typeof amount === 'number' && Number.isFinite(amount)) {
          out.indicatorValues.push({
            indicator: label,
            value: `${scoutPriceCurrency} ${formatNumber(amount, { maximumFractionDigits: 0 })}`,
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
const TOOL_HEADER_VERB_CLASS = 'shrink-0 font-normal text-zinc-400'
const TOOL_HEADER_ROW_CLASS = 'inline-flex min-w-0 max-w-full items-center gap-1.5'
const THINKING_SUMMARY_CLASS =
  'vestry-type-normal inline-flex items-baseline text-zinc-500 transition-colors'

/** Fade in/out for timeline rows — matches expand/collapse easing in this file */
const THINKING_TIMELINE_EASE = [0.19, 1, 0.22, 1] as const
const THINKING_TIMELINE_FADE_SEC = 0.2

/** Bounded height for motion (avoid `height: 'auto'` — repeated layout thrash when collapsing). */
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
    <Shimmer as="span" cadenced className={className} textSwapOnChange={false}>
      {text}
    </Shimmer>
  )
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
          <span className="vestry-type-small text-zinc-400 truncate max-w-[200px]">{m[2]}</span>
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

/** Inline tool header: verb immediately followed by name / counts (no fixed verb column). */
const renderAlignedToolHeaderAction = (
  action: string,
  chevron: ReactNode | null,
  isActive = false
) => {
  const completed = action.match(/^Completed\s+(.+)$/)
  if (completed) {
    return (
      <div className={TOOL_HEADER_ROW_CLASS}>
        <span className="shrink-0 font-normal text-zinc-700">{TOOL_FINISHED_VERB}</span>{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
          <span className="vcw-tool-name">{completed[1]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const calling = action.match(/^Calling\s+(.+)$/)
  if (calling) {
    return (
      <div className={TOOL_HEADER_ROW_CLASS}>
        {renderStatusText('Calling', isActive, TOOL_HEADER_VERB_CLASS)}{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
          <span className="vcw-tool-name">{calling[1]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const executing = action.match(/^Executing\s+(.+)$/)
  if (executing) {
    return (
      <div className={TOOL_HEADER_ROW_CLASS}>
        {renderStatusText('Executing', isActive, TOOL_HEADER_VERB_CLASS)}{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
          <span className="vcw-tool-name">{executing[1]}</span>
          {chevron}
        </span>
      </div>
    )
  }
  const askingQuestion = action.match(/^Asking(?:\s+(\d+))?\s+questions?$/)
  if (askingQuestion) {
    const count = askingQuestion[1] ?? null
    return (
      <div className={TOOL_HEADER_ROW_CLASS}>
        {renderStatusText('Asking', isActive, TOOL_HEADER_VERB_CLASS)}{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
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
      <div className={TOOL_HEADER_ROW_CLASS}>
        <span className="shrink-0 font-normal text-zinc-700">Asked</span>{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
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
      <div className={TOOL_HEADER_ROW_CLASS}>
        {renderStatusText(matchedSkills[1], isActive, TOOL_HEADER_VERB_CLASS)}{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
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
      <div className={TOOL_HEADER_ROW_CLASS}>
        <span className={TOOL_HEADER_VERB_CLASS}>Failed</span>{' '}
        <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
          <span className="vcw-tool-name">{failed[1]}</span>
          <span className="vestry-type-small text-zinc-400 truncate max-w-[200px]">
            {failed[2]}
          </span>
          {chevron}
        </span>
      </div>
    )
  }
  if (isActive) {
    const [verb, ...detailParts] = action.split(/\s+/)
    const detail = detailParts.join(' ')
    return (
      <span className="inline-flex items-baseline gap-1.5 text-zinc-700">
        {renderStatusText(verb, true, 'shrink-0 font-normal text-zinc-400')}
        <span className="min-w-0 flex items-baseline gap-1.5">
          {detail}
          {chevron}
        </span>
      </span>
    )
  }
  return (
    <span className="inline-flex items-baseline gap-1.5 text-zinc-700">
      {renderStepAction(action)}
      {chevron}
    </span>
  )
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

const renderStructuredToolHeaderAction = (
  display: ToolDisplayMetadata,
  chevron: ReactNode | null,
  action: string,
  isActive = false
) => {
  const label = display.label?.trim() || null
  const name = display.user_facing_name

  if (display.transparent_wrapper && label) {
    return (
      <span className="flex items-baseline gap-1.5 text-zinc-700">
        {renderStatusText(label, isActive, '')}
        {chevron}
      </span>
    )
  }

  const verb = structuredToolVerb(display, isActive)

  return (
    <div className={TOOL_HEADER_ROW_CLASS}>
      {renderStatusText(verb, isActive, TOOL_HEADER_VERB_CLASS)}{' '}
      <span className="min-w-0 flex items-baseline gap-1.5 text-zinc-700">
        <span className="vcw-tool-name">{name}</span>
        {chevron}
      </span>
    </div>
  )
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

/** Normalize persisted pre-detail rows at the renderer boundary; new rows carry `details`. */
const legacyToolActivityDetails = (
  metadata: MetadataValue,
  toolName: string | null
): ToolActivityDetails | null => {
  if (toolName === 'ask_user_question') return null
  const outputKey = hasOwn(metadata, 'output')
    ? 'output'
    : hasOwn(metadata, 'result')
      ? 'result'
      : hasOwn(metadata, 'content_items')
        ? 'content_items'
        : hasOwn(metadata, 'changes')
          ? 'changes'
          : null
  const hasInvocationDetails =
    hasOwn(metadata, 'arguments') ||
    outputKey !== null ||
    hasOwn(metadata, 'error') ||
    hasOwn(metadata, 'summary')
  const displayState =
    toToolDisplayMetadata(metadata.display)?.state ??
    toStringValue(asRecord(metadata.display)?.state)
  const hasLifecycleDetails =
    toolName !== null && (hasOwn(metadata, 'status') || displayState !== undefined)
  if (!hasInvocationDetails && !hasLifecycleDetails) return null

  const rawStatus = (toStringValue(metadata.status) ?? displayState)?.toLowerCase()
  const status: ToolActivityDetails['status'] =
    rawStatus === 'success' || rawStatus === 'completed'
      ? 'success'
      : rawStatus === 'error' || rawStatus === 'failed' || rawStatus === 'declined'
        ? 'error'
        : 'inProgress'
  return {
    status,
    ...(hasOwn(metadata, 'arguments') ? { arguments: metadata.arguments } : {}),
    ...(hasOwn(metadata, 'summary') ? { summary: toStringValue(metadata.summary) } : {}),
    ...(outputKey ? { output: metadata[outputKey] } : {}),
    ...(hasOwn(metadata, 'error') ? { error: metadata.error } : {}),
    ...(hasOwn(metadata, 'duration_ms') ? { durationMs: toNumberValue(metadata.duration_ms) } : {}),
  }
}

const toolResultText = (
  details: ToolActivityDetails | null,
  display: ToolDisplayMetadata | null
): string | null => {
  if (!details || details.status === 'inProgress') return null
  const displayLabel = toStringValue(display?.label)
  if (displayLabel) return displayLabel
  const summary = toStringValue(details.summary)
  if (summary) return summary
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

export const webSearchActivityAction = (item: WorkActivityItem): string => {
  const details = item.details
  if (item.status === 'failed') {
    return details?.error ? `Failed web search: ${details.error}` : 'Failed web search'
  }

  if (item.status === 'started') {
    const query = details?.query ?? details?.queries[0] ?? null
    return query ? `Searching: ${query}` : 'Searching the web'
  }

  const sourceCount = details?.sources.length ?? 0
  return sourceCount > 0
    ? `Searched ${sourceCount} ${sourceCount === 1 ? 'source' : 'sources'}`
    : 'Searched the web'
}

/** Shared tool row used by both the legacy Thinking block and the ordered run timeline. */
export const ToolActivityRow = ({
  step,
  isActive = false,
  details: canonicalDetails,
  webSearchDetails,
  leadingVisual,
}: {
  step: LogChunk
  isActive?: boolean
  details?: ToolActivityDetails
  webSearchDetails?: WorkActivityItem['details']
  leadingVisual?: ReactNode
}) => {
  const [isExpanded, setIsExpanded] = useState(false)
  const layoutChange = useChatScrollLayoutChange()
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const { currency: reportingCurrency } = useReportingCurrency()

  const eventMetadata = (step.metadata ?? {}) as MetadataValue
  const toolName = toStringValue(eventMetadata.tool)
  const details = canonicalDetails ?? legacyToolActivityDetails(eventMetadata, toolName)
  const outputMetadata = asRecord(details?.output)
  const metadata = mergeToolResultMetadata(eventMetadata, outputMetadata)
  const effectiveToolName = toStringValue(metadata.tool_name) ?? toolName
  const metadataKeys = Object.keys(metadata).sort()
  const display = toToolDisplayMetadata(metadata.display)
  const resultText = toolResultText(details, display)
  const shouldShimmer =
    isActive &&
    display?.state !== 'error' &&
    !/^(Failed|Question cancelled|Denied|Rejected|Expired)\b/.test(step.action)
  const displayAction = shouldShimmer ? toInProgressAction(step.action) : step.action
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
  const formulaTableData =
    effectiveToolName?.split('.').pop() === 'quant_eval_formula' && indicatorValues.length > 0
      ? indicatorValues
      : null
  const ledgerTransactionRows = ledgerTransactionRowsFromMetadata(effectiveToolName, metadata)
  const ledgerAccountRows = ledgerAccountRowsFromMetadata(effectiveToolName, metadata)
  const toolSearchRows = toolSearchRowsFromMetadata(effectiveToolName, metadata)
  const goalPortfolioRows = goalPortfolioRowsFromMetadata(effectiveToolName, metadata)
  const webSearchTables = webSearchTablesFromDetails(webSearchDetails)
  const standardToolTables = [
    ...webSearchTables,
    ...standardToolTablesFromMetadata(effectiveToolName, metadata),
  ]
  const reasoning = toStringValue(metadata.reasoning) ?? toolDisplay.reasoning
  const artifactRef = display?.artifact_ref ?? null
  const shockProfile = toStringValue(metadata.shock_profile)
  const shockIncomeDropPct = toNumberValue(metadata.shock_income_drop_pct)
  const shockExpenseIncreasePct = toNumberValue(metadata.shock_expense_increase_pct)
  const shockIncomeDisplay =
    shockIncomeDropPct != null ? formatPercentValue(-shockIncomeDropPct * 100) : null
  const shockExpenseDisplay =
    shockExpenseIncreasePct != null ? formatPercentValue(shockExpenseIncreasePct * 100) : null
  const hasShockParams = Boolean(shockProfile || shockIncomeDisplay || shockExpenseDisplay)
  const sourceItems =
    webSearchDetails && webSearchDetails.sources.length > 0
      ? webSearchDetails.sources.map((source) => ({
          label: source.title ?? toSourceLabel(source.url),
          href: toSourceHref(source.url),
        }))
      : sourceUris.length > 0
        ? sourceUris.map((uri: string) => ({ label: toSourceLabel(uri), href: toSourceHref(uri) }))
        : sources.map((s: string) => ({ label: s, href: undefined as string | undefined }))
  const foundSourcesMatch = step.action.match(/Found\s+\d+\s+results\s+from\s+(\d+)\s+sources/)
  const synthesizingMatch = step.action.match(/Synthesizing\s+(\d+)\s+sources/)
  const actionCount = foundSourcesMatch
    ? Number.parseInt(foundSourcesMatch[1], 10)
    : synthesizingMatch
      ? Number.parseInt(synthesizingMatch[1], 10)
      : 0
  const totalSourceCount = webSearchDetails
    ? webSearchDetails.sources.length
    : actionCount > 0
      ? actionCount
      : sourceCount
  const sourceOverflowCount =
    totalSourceCount > sourceItems.length ? totalSourceCount - sourceItems.length : 0

  const showTickers = tickers.length > 0 && tickerValues.length === 0
  const showIndicators = indicators.length > 0 && indicatorValues.length === 0
  const hasMetadata = Boolean(
    resultText ||
      webSearchDetails ||
      sourceItems.length ||
      matchedSkills.length ||
      showTickers ||
      showIndicators ||
      tickerValues.length ||
      indicatorValues.length ||
      artifactRef ||
      reasoning ||
      hasShockParams ||
      ledgerTransactionRows.length > 0 ||
      ledgerAccountRows.length > 0 ||
      toolSearchRows.length > 0 ||
      goalPortfolioRows.length > 0 ||
      standardToolTables.length > 0 ||
      details?.artifacts?.length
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
    sourceItems,
    sources,
    sourceUris,
  ])

  const chevronControl = (
    <motion.span
      aria-hidden="true"
      animate={{ rotate: isExpanded ? 90 : 0 }}
      transition={
        shouldReduceMotion ? { duration: 0 } : { duration: 0.3, ease: [...THINKING_TIMELINE_EASE] }
      }
      className={`self-center text-zinc-400 transition-opacity ${
        isExpanded ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
      }`}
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
  const headerWithVisual = (
    <span className="vcw-tool-header-contents">
      {leadingVisual}
      {header}
    </span>
  )
  const staticHeaderWithVisual = (
    <span className="vcw-tool-header-contents">
      {leadingVisual}
      {staticHeader}
    </span>
  )
  const headerAriaLabel = display
    ? display.transparent_wrapper && display.label
      ? display.label
      : `${structuredToolVerb(display, shouldShimmer)} ${display.user_facing_name}`
    : displayAction.replace(/^Completed\s+/, `${TOOL_FINISHED_VERB} `)

  const hasStructuredPrimaryResult = Boolean(
    tickerValues.length ||
      showTickers ||
      indicatorValues.length ||
      showIndicators ||
      ledgerTransactionRows.length ||
      ledgerAccountRows.length ||
      toolSearchRows.length ||
      goalPortfolioRows.length ||
      standardToolTables.length
  )
  const hasPrimaryResult = Boolean(resultText || hasStructuredPrimaryResult)
  const metadataPanel = (
    <div className="vcw-tool-detail-panel vestry-type-detail">
      {hasPrimaryResult ? (
        <div
          className={`vcw-tool-result-surface${expenseTableData || formulaTableData || tickerValues.length || indicatorValues.length || ledgerTransactionRows.length || ledgerAccountRows.length || toolSearchRows.length || goalPortfolioRows.length || standardToolTables.length ? ' vcw-tool-result-table-surface' : ''}`}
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
                : formulaTableData
                  ? renderFormulaResultsTable(formulaTableData)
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
          {toolSearchRows.length > 0 ? (
            <div className="vcw-tool-result-content">{renderToolSearchTable(toolSearchRows)}</div>
          ) : null}
          {goalPortfolioRows.length > 0 ? (
            <div className="vcw-tool-result-content">
              {renderGoalPortfolioTable(goalPortfolioRows)}
            </div>
          ) : null}
          {standardToolTables.map((table) => (
            <div key={table.ariaLabel} className="vcw-tool-result-content">
              {renderStandardToolTable(table)}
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
              <div key={artifact.artifact_id} className="text-zinc-600">
                {artifact.title ?? artifact.artifact_id}
                <span className="ml-2 text-zinc-400">{artifact.kind}</span>
              </div>
            ))}
          </div>
        )}
      {!webSearchDetails &&
        sourceItems.length > 0 &&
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
      {hasShockParams &&
        renderMetaRow(
          'Shock',
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {shockProfile && (
              <span>
                <span className="text-zinc-500">Profile</span>
                <span className="ml-2 font-mono text-zinc-700 tracking-tight">{shockProfile}</span>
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
      {reasoning && renderMetaRow('Reason', <span className="text-zinc-500">{reasoning}</span>)}
    </div>
  )

  return (
    <div className="flex min-w-0 flex-col py-0">
      {hasMetadata ? (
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
            {headerWithVisual}
          </div>
        </div>
      ) : (
        <div
          className="vestry-type-normal flex items-center justify-between gap-4 text-zinc-700"
          data-work-status-text
        >
          <div className="min-w-0 flex-1">{staticHeaderWithVisual}</div>
        </div>
      )}
      <CommentaryDisclosure
        id={panelId}
        open={isExpanded}
        onAnimationComplete={layoutChange.finishLayoutChange}
        persistent
      >
        {metadataPanel}
      </CommentaryDisclosure>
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

const liveThinkingDurationMs = (thinkingStartMs: number, nowMs = Date.now()): number => {
  if (!Number.isFinite(thinkingStartMs) || thinkingStartMs < 1_000_000_000_000) return 0
  if (!Number.isFinite(nowMs) || nowMs <= thinkingStartMs) return 0
  return nowMs - thinkingStartMs
}

/** RAG "Retrieved … context" rows — hidden from the timeline (older sessions may still have them). */
const RETRIEVED_CONTEXT_ACTION_RE = /^Retrieved [\w_]+ context$/

interface ThinkingBlockProps {
  steps: ThinkingTimelineEvent[]
  runTimeline?: RunTimelineItem[]
  /** Run-local evidence used by commentary markers before the final graph commits. */
  liveEvidence?: MaterializedToolEvidence[]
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
  /** Rich renderer used by the ordered runtime timeline (permissions, proposals, etc.). */
  renderRunItem?: (
    item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
    context: RunTimelineRenderContext
  ) => ReactNode
  /** Keep completed blocks open when they still contain an action the user must take. */
  collapseOnComplete?: boolean
}

const ThinkingBlockComponent = ({
  steps,
  runTimeline = [],
  liveEvidence = [],
  messageScopeId = 'thinking',
  startTime,
  isComplete,
  completedDurationMs,
  usage,
  pricingModelId,
  renderRunItem,
  collapseOnComplete = true,
}: ThinkingBlockProps) => {
  const [isExpanded, setIsExpanded] = useState(() => !isComplete || !collapseOnComplete)
  const [elapsed, setElapsed] = useState(0)
  const panelId = useId()
  const shouldReduceMotion = useReducedMotion()
  const layoutChange = useChatScrollLayoutChange()
  const isExpandedRef = useRef(isExpanded)
  isExpandedRef.current = isExpanded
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

    let resolved: number | undefined
    if (
      typeof completedDurationMs === 'number' &&
      Number.isFinite(completedDurationMs) &&
      completedDurationMs > 0
    ) {
      // Codex renders the completed Work duration from the canonical Turn,
      // not from partial per-item elapsed values.
      resolved = completedDurationMs
    } else if (typeof maxDelta === 'number') {
      resolved = maxDelta
    } else if (typeof lastStepElapsed === 'number') {
      resolved = lastStepElapsed
    } else if (typeof maxAnyElapsed === 'number') {
      resolved = maxAnyElapsed
    } else if (typeof fromTimestamps === 'number') {
      resolved = fromTimestamps
    }
    // Codex freezes the last working clock when the Work divider switches to
    // `worked`, then replaces it only when a durable completion time arrives.
    // Keeping the live value avoids the transient `Worked for 0s` state while
    // the canonical turn terminal is still in flight.
    if (resolved !== undefined) setElapsed(resolved)
  }, [isComplete, steps, completedDurationMs, startTime])
  useEffect(() => {
    if (isComplete) {
      return
    }
    const updateElapsed = () => setElapsed(liveThinkingDurationMs(startTime))
    updateElapsed()
    const timer = window.setInterval(updateElapsed, 1000)
    return () => window.clearInterval(timer)
  }, [isComplete, startTime])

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

    const isRuntimeInfraNoise = (step: LogChunk): boolean => step.action === 'Response ready'

    const segments: InterleavedSegment[] = []
    for (const event of steps) {
      if (isReasoningDelta(event)) continue
      if (!isLogChunk(event)) continue

      if (event.action === 'Model reasoning') continue
      if (isRuntimeInfraNoise(event)) continue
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

  // Canonical runtime items own modern runs. Legacy log chunks are retained
  // only for persisted sessions that predate the ordered run timeline.
  const visibleLegacyInterleaved = runTimeline.length === 0 ? interleaved : []
  const hasTimelineContent = visibleLegacyInterleaved.length > 0 || runTimeline.length > 0
  const hasContent = hasTimelineContent
  useLayoutEffect(() => {
    if (!isComplete || !collapseOnComplete || !isExpandedRef.current) return
    layoutChange.beginLayoutChange({
      source: 'working',
      action: 'auto-collapse',
      targetId: panelId,
      label: 'Working timeline completed',
    })
    setIsExpanded(false)
    if (!hasContent) layoutChange.finishLayoutChange()
  }, [collapseOnComplete, hasContent, isComplete, layoutChange])
  const hasActiveRunTimelineItem = hasActiveRunTimelineCandidate(runTimeline)
  const activeInterleavedIndex =
    !isComplete && !hasActiveRunTimelineItem ? visibleLegacyInterleaved.length - 1 : -1

  const elapsedDuration = formatElapsedDuration(elapsed)
  const workingDurationLabel = elapsed < 1_000 ? 'Working' : `Working for ${elapsedDuration}`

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

  const timelineFadeTransition = shouldReduceMotion
    ? { duration: 0 }
    : { duration: THINKING_TIMELINE_FADE_SEC, ease: THINKING_TIMELINE_EASE }

  const timeline = (
    <div>
      {visibleLegacyInterleaved.length > 0 ? (
        <div className="space-y-1.5 py-0.5">
          <AnimatePresence mode="popLayout">
            {visibleLegacyInterleaved.map((seg, i) => {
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
        liveEvidence={liveEvidence}
        renderItem={
          renderRunItem ??
          ((item, context) =>
            'step' in item ? (
              <ToolActivityRow
                step={item.step}
                isActive={context.isActive}
                details={item.kind === 'tool' ? item.details : undefined}
                leadingVisual={context.leadingVisual}
              />
            ) : null)
        }
      />
    </div>
  )

  return (
    <div className="vestry-chat-working vcw-turn-collapse my-4" data-thinking-panel>
      <div className="vcw-completed-turn-header">
        <button
          type="button"
          onClick={() => {
            layoutChange.beginLayoutChange({
              source: 'working',
              action: isExpanded ? 'collapse' : 'expand',
              targetId: panelId,
              label: isComplete ? `Worked for ${elapsedDuration}` : workingDurationLabel,
            })
            setIsExpanded((expanded) => !expanded)
          }}
          aria-expanded={isExpanded}
          aria-controls={panelId}
          className="vcw-turn-collapse-toggle"
          title={runCostTitle}
        >
          <span data-thinking-summary className={THINKING_SUMMARY_CLASS}>
            {isComplete ? `Worked for ${elapsedDuration}` : workingDurationLabel}
          </span>
          <motion.span
            aria-hidden="true"
            animate={{ rotate: isExpanded ? 90 : 0 }}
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
      {hasTimelineContent ? (
        <CommentaryDisclosure
          open={isExpanded}
          onAnimationComplete={layoutChange.finishLayoutChange}
          persistent
        >
          <section
            id={panelId}
            aria-label="Work timeline"
            className="vcw-turn-expanded-content pr-1"
          >
            {timeline}
          </section>
        </CommentaryDisclosure>
      ) : null}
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
  prev.reasoningText === next.reasoningText &&
  prev.completedDurationMs === next.completedDurationMs &&
  prev.usage === next.usage &&
  prev.pricingModelId === next.pricingModelId &&
  prev.renderRunItem === next.renderRunItem &&
  prev.collapseOnComplete === next.collapseOnComplete

export const ThinkingBlock = memo(ThinkingBlockComponent, areThinkingBlockPropsEqual)
ThinkingBlock.displayName = 'ThinkingBlock'
