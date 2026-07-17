import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { Button } from '@/components/ui/Button'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { ApiError } from '@/shared/api'
import {
  AlertCircleIcon,
  ArrowRight01Icon,
  CheckmarkCircle02Icon,
  File02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useReducedMotion } from 'framer-motion'
import { type MutableRefObject, useEffect, useMemo, useRef, useState } from 'react'
import { CsvImportJourney } from './CsvImportJourney'
import {
  approveCsvImport,
  approveCsvImportProposalGroup,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRows,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  retryCsvImport,
  updateCsvImportMapping,
  updateCsvImportRowDecisions,
} from './api'
import type {
  CsvImportCanonicalField,
  CsvImportConfidenceBand,
  CsvImportEntityMatch,
  CsvImportMapping,
  CsvImportQuestion,
  CsvImportRow,
  CsvImportRowDecision,
  CsvImportRowsResponse,
  CsvImportSession,
} from './types'

const DEFAULT_PAGE_SIZE = 50
const POLLING_STATUSES = new Set(['queued', 'parsing', 'analyzing', 'committing'])
const REVIEW_STATUSES = new Set(['needs_input', 'ready'])
const FIELD_LABELS: Record<CsvImportCanonicalField, string> = {
  date: 'Date',
  description: 'Description',
  amount: 'Amount',
  settled_amount: 'Actual settled amount',
  settled_currency: 'Settled currency',
  executed_fx_rate: 'Executed FX rate',
  debit: 'Debit',
  credit: 'Credit',
  currency: 'Currency',
  account: 'Account',
  category: 'Category',
  merchant: 'Merchant',
  transaction_id: 'Transaction ID',
  balance: 'Balance',
}
const MAPPABLE_QUESTION_IDS = new Set<CsvImportCanonicalField>(
  Object.keys(FIELD_LABELS) as CsvImportCanonicalField[]
)
const FX_MAPPING_FIELDS = [
  'settled_amount',
  'settled_currency',
  'executed_fx_rate',
] as const satisfies readonly CsvImportCanonicalField[]

export interface CsvImportReviewWorkspaceProps {
  session: CsvImportSession
  onSessionChange: (session: CsvImportSession) => void
  pageSize?: number
}

function transactionLabel(count: number): string {
  return `${count.toLocaleString()} ${count === 1 ? 'transaction' : 'transactions'}`
}

function confidenceLevel(confidence: number): MatchConfidence {
  if (confidence >= 0.9) return 'high'
  if (confidence >= 0.7) return 'medium'
  return 'low'
}

function confidencePercent(confidence: number): number {
  return Math.max(0, Math.min(100, Math.round(confidence * 100)))
}

function formatDate(value?: string | null): string {
  if (!value) return 'Not detected'
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('en-HK', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(date)
}

function formatDateRange(session: CsvImportSession): string {
  if (!session.date_range) return 'Not detected'
  const start = formatDate(session.date_range.start)
  const end = formatDate(session.date_range.end)
  return start === end ? start : `${start} – ${end}`
}

function entityName(entity: CsvImportRow['account'] | CsvImportRow['category']): string {
  if (!entity) return 'Unresolved'
  return entity.path?.length ? entity.path.join(' / ') : entity.name
}

function rowTitle(row: CsvImportRow): string {
  return row.description?.trim() || `Row ${row.row_number}`
}

function rowReasons(row: CsvImportRow): string[] {
  const reasons = [...row.issues]
  if (row.semantic?.reason && !reasons.includes(row.semantic.reason))
    reasons.push(row.semantic.reason)
  if (reasons.length === 0 && row.duplicate_status !== 'none') {
    reasons.push(
      row.duplicate_status === 'exact'
        ? 'This row matches an existing transaction.'
        : 'This row may match an existing transaction.'
    )
  }
  if (reasons.length > 0) return reasons
  if (row.decision === 'include') return ['This row is currently included in the import.']
  if (row.decision === 'exclude') return ['This row is currently excluded from the import.']
  return ['This row needs a decision before import.']
}

function entityIdentity(entity: CsvImportRow['account']): string | null {
  if (!entity) return null
  if (entity.id) return `id:${entity.id}`
  return `name:${entity.path?.join('/') || entity.name}`.toLocaleLowerCase()
}

function entityCanCommit(
  entity: CsvImportRow['account'],
  matches: CsvImportEntityMatch[]
): boolean {
  if (!entity) return false
  if (entity.id) return true
  const entityLabel = entity.path?.at(-1) || entity.name
  return matches.some((match) => {
    if (match.resolution !== 'create') return false
    const matchLabel = match.path?.at(-1) || match.entity_name || match.source_value
    return matchLabel.toLocaleLowerCase() === entityLabel.toLocaleLowerCase()
  })
}

function includeBlockers(row: CsvImportRow, accountMatches: CsvImportEntityMatch[]): string[] {
  const blockers: string[] = []
  if (!row.date) blockers.push('date')
  if (!row.amount) blockers.push('non-zero amount')
  if (!row.currency) blockers.push('currency')
  if (!entityCanCommit(row.account, accountMatches)) blockers.push('resolved account')
  if (!row.transaction_type || !['expense', 'income', 'transfer'].includes(row.transaction_type)) {
    blockers.push('valid transaction type')
  }
  if (row.transaction_type === 'transfer') {
    if (!entityCanCommit(row.counter_account, accountMatches))
      blockers.push('resolved destination account')
    else if (entityIdentity(row.account) === entityIdentity(row.counter_account)) {
      blockers.push('a different destination account')
    }
  }
  if (
    row.issues.some((issue) =>
      /Historical FX is unavailable|cross-currency transfer needs|settled amount is invalid|settled currency|executed FX rate/i.test(
        issue
      )
    )
  ) {
    blockers.push('valid FX settlement details')
  }
  return blockers
}

function createApprovalKey(sessionId: string, version: number): string {
  const entropy =
    typeof globalThis.crypto?.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `csv-import-${sessionId}-${version}-${entropy}`
}

function mappingTransformation(field: CsvImportCanonicalField): string {
  if (field === 'date') return 'date_parse'
  if (field === 'amount') return 'signed'
  return 'identity'
}

function userFacingImportFailure(error?: string | null): string {
  if (!error) return 'This import could not continue.'
  if (
    /(?:Traceback|__init__|unexpected keyword argument|TransactionWriteService|IntegrityError|ProgrammingError|SQLAlchemy)/i.test(
      error
    )
  ) {
    return 'Vestry could not post this batch. No ledger entries were posted.'
  }
  return error
}

function fieldsForMappingUpdate(
  mapping: CsvImportMapping,
  edits: Partial<Record<CsvImportCanonicalField, string>>
): CsvImportMapping['fields'] {
  const fields = mapping.fields.flatMap((field) => {
    const debitCreditAmount =
      field.canonical_field === 'amount' &&
      (field.transformation === 'debit_credit' || mapping.amount_direction === 'debit_credit') &&
      field.source_columns.length >= 2
    if (debitCreditAmount) {
      return [
        {
          canonical_field: 'debit' as const,
          source_columns: [edits.debit || field.source_columns[0]],
          transformation: 'identity',
          confidence: field.confidence,
        },
        {
          canonical_field: 'credit' as const,
          source_columns: [edits.credit || field.source_columns[1]],
          transformation: 'identity',
          confidence: field.confidence,
        },
      ]
    }
    const editedSource = edits[field.canonical_field]
    return [
      {
        ...field,
        source_columns: editedSource ? [editedSource] : [...field.source_columns],
      },
    ]
  })
  const existingFields = new Set(fields.map((field) => field.canonical_field))
  for (const [canonicalField, sourceColumn] of Object.entries(edits) as [
    CsvImportCanonicalField,
    string | undefined,
  ][]) {
    if (!sourceColumn || existingFields.has(canonicalField)) continue
    fields.push({
      canonical_field: canonicalField,
      source_columns: [sourceColumn],
      transformation: mappingTransformation(canonicalField),
      confidence: 1,
    })
  }
  return fields
}

function optionsForQuestion(question: CsvImportQuestion, rawHeaders: string[]) {
  if (question.options?.length) return question.options
  if (MAPPABLE_QUESTION_IDS.has(question.id as CsvImportCanonicalField)) {
    return rawHeaders.map((header) => ({ value: header, label: header }))
  }
  return []
}

function WorkspaceHeader({
  title,
  description,
  session,
}: {
  title: string
  description: string
  session: CsvImportSession
}) {
  return (
    <header className="flex shrink-0 items-start gap-4 border-b border-zinc-100 px-6 py-4 lg:px-8">
      <HugeiconsIcon
        icon={File02Icon}
        size={17}
        strokeWidth={1.6}
        className="mt-1 shrink-0 text-zinc-400"
        aria-hidden
      />
      <div className="min-w-0 flex-1">
        <h1
          id="csv-review-workspace-title"
          className="text-lg font-medium tracking-[-0.025em] text-zinc-950"
        >
          {title}
        </h1>
        <p className="mt-1 text-xs leading-5 text-zinc-500">{description}</p>
        <p className="mt-1 truncate text-[10px] tabular-nums text-zinc-400">
          {session.filename} · {session.counts.total.toLocaleString()} rows
        </p>
      </div>
    </header>
  )
}

function InitialRowsSkeleton() {
  return (
    <div
      data-testid="csv-review-skeleton"
      className="space-y-2 p-4"
      aria-label="Loading import rows"
    >
      {[0, 1, 2, 3, 4, 5].map((item) => (
        <div key={item} className="flex h-14 items-center gap-4 border-b border-zinc-100 px-2">
          <Skeleton className="h-3 w-8" />
          <Skeleton className="h-3 flex-1" />
          <Skeleton className="h-3 w-16" />
        </div>
      ))}
    </div>
  )
}

function QueueDecisionStatus({ decision }: { decision: CsvImportRowDecision }) {
  if (decision === 'include') {
    return (
      <span
        className="inline-flex items-center text-zinc-700"
        aria-label="Included"
        title="Included"
      >
        <HugeiconsIcon icon={CheckmarkCircle02Icon} size={15} strokeWidth={1.7} aria-hidden />
      </span>
    )
  }

  return (
    <span className={cn('text-[11px]', decision === 'pending' ? 'text-zinc-700' : 'text-zinc-400')}>
      {decision === 'pending' ? 'Pending' : 'Excluded'}
    </span>
  )
}

function ReviewQueue({
  data,
  selectedRowId,
  refreshing,
  onSelect,
  buttonRefs,
}: {
  data: CsvImportRowsResponse
  selectedRowId: string | null
  refreshing: boolean
  onSelect: (rowId: string) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  if (data.items.length === 0) {
    return (
      <div className="flex min-h-64 flex-col items-center justify-center px-6 text-center">
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={22}
          strokeWidth={1.5}
          className="text-zinc-400"
          aria-hidden
        />
        <p className="mt-3 text-sm font-medium text-zinc-800">No rows in this queue</p>
        <p className="mt-1 text-xs text-zinc-500">
          Change the filters or continue when the import is ready.
        </p>
      </div>
    )
  }

  return (
    <table
      className="w-full min-w-[700px] table-fixed border-collapse"
      aria-label="CSV rows awaiting review"
    >
      <thead className="sticky top-0 z-10 bg-white">
        <tr className="border-b border-zinc-100">
          <th scope="col" className="h-8 w-14 px-3 text-left text-[11px] font-normal text-zinc-400">
            Row
          </th>
          <th scope="col" className="h-8 px-3 text-left text-[11px] font-normal text-zinc-400">
            Transaction
          </th>
          <th
            scope="col"
            className="h-8 w-32 px-3 text-right text-[11px] font-normal text-zinc-400"
          >
            Amount
          </th>
          <th
            scope="col"
            className="h-8 w-24 px-3 text-right text-[11px] font-normal text-zinc-400"
          >
            Confidence
          </th>
          <th
            scope="col"
            className="h-8 w-20 px-3 text-right text-[11px] font-normal text-zinc-400"
          >
            Status
          </th>
        </tr>
      </thead>
      <tbody aria-busy={refreshing}>
        {data.items.map((row) => {
          const selected = row.id === selectedRowId
          const percent = confidencePercent(row.confidence)
          return (
            <tr
              key={row.id}
              className={cn(
                'border-b border-zinc-100 hover:bg-zinc-50/60',
                selected && 'bg-zinc-50'
              )}
            >
              <td className="px-3 py-3 align-middle text-[11px] tabular-nums text-zinc-400">
                {row.row_number}
              </td>
              <td className="p-0">
                <button
                  ref={(node) => {
                    if (node) buttonRefs.current.set(row.id, node)
                    else buttonRefs.current.delete(row.id)
                  }}
                  type="button"
                  disabled={refreshing}
                  aria-current={selected ? 'true' : undefined}
                  aria-label={`Review row ${row.row_number}: ${rowTitle(row)}`}
                  onClick={() => onSelect(row.id)}
                  className="block w-full min-w-0 px-3 py-3 text-left outline-none transition-[background-color,color] duration-150 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-300"
                >
                  <span className="block truncate text-[13px] font-normal leading-snug text-zinc-900">
                    {rowTitle(row)}
                  </span>
                </button>
              </td>
              <td className="px-3 py-3 text-right align-middle text-[13px] tabular-nums text-zinc-900">
                {row.amount !== null && row.amount !== undefined && row.currency ? (
                  <MoneyParts
                    amount={row.amount}
                    currency={row.currency}
                    options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  />
                ) : (
                  '—'
                )}
              </td>
              <td className="px-3 py-3 text-right align-middle">
                <ConfidenceMeter
                  level={confidenceLevel(row.confidence)}
                  percent={percent}
                  title={`${percent}% confidence`}
                  aria-label={`${percent}% confidence`}
                />
              </td>
              <td className="px-3 py-3 text-right align-middle">
                <QueueDecisionStatus decision={row.decision} />
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function RowDetail({
  row,
  pending,
  reduceMotion,
  canEditSetup,
  accountMatches,
  onDecision,
  onEditSetup,
}: {
  row: CsvImportRow
  pending: boolean
  reduceMotion: boolean
  canEditSetup: boolean
  accountMatches: CsvImportEntityMatch[]
  onDecision: (decision: 'include' | 'exclude') => void
  onEditSetup: () => void
}) {
  const percent = confidencePercent(row.confidence)
  const blockers = includeBlockers(row, accountMatches)
  const contextTitle = row.decision === 'pending' ? 'Why this needs review' : 'Decision context'
  const transfer = row.transaction_type === 'transfer'
  const interpretationRows = transfer
    ? [
        [
          'Decision',
          row.decision === 'pending'
            ? 'Pending'
            : row.decision === 'include'
              ? 'Included'
              : 'Excluded',
        ],
        ['From account', entityName(row.account)],
        ['To account', entityName(row.counter_account)],
        [
          'Related rows',
          row.semantic?.related_row_numbers.length
            ? row.semantic.related_row_numbers.map((rowNumber) => `Row ${rowNumber}`).join(', ')
            : 'None linked',
        ],
        [
          'Duplicate check',
          row.duplicate_status === 'none'
            ? 'No match found'
            : row.duplicate_status === 'exact'
              ? 'Exact match'
              : 'Possible match',
        ],
      ]
    : [
        [
          'Decision',
          row.decision === 'pending'
            ? 'Pending'
            : row.decision === 'include'
              ? 'Included'
              : 'Excluded',
        ],
        ['Account', entityName(row.account)],
        ['Category', entityName(row.category)],
        [
          'Classification',
          row.semantic?.classification?.replaceAll('_', ' ') ||
            row.transaction_type ||
            'Not detected',
        ],
        [
          'Duplicate check',
          row.duplicate_status === 'none'
            ? 'No match found'
            : row.duplicate_status === 'exact'
              ? 'Exact match'
              : 'Possible match',
        ],
      ]
  return (
    <motion.div
      key={row.id}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: reduceMotion ? 0 : 0.16, ease: [0.2, 0, 0, 1] }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6 lg:px-8">
        <div
          data-testid="csv-row-detail-summary"
          className="grid grid-cols-[minmax(0,1fr)_minmax(136px,max-content)] items-start gap-x-4 gap-y-2 border-b border-zinc-100 pb-5"
        >
          <h2 className="min-w-0 break-words text-xl font-medium tracking-[-0.025em] text-zinc-950 [overflow-wrap:anywhere]">
            {rowTitle(row)}
          </h2>
          <div className="min-w-0 justify-self-end text-right">
            {transfer ? (
              <dl className="space-y-1.5 whitespace-nowrap">
                <div>
                  <dt className="text-[10px] text-zinc-500">Sent</dt>
                  <dd className="mt-0.5 text-lg font-medium text-zinc-950">
                    {row.amount !== null && row.amount !== undefined && row.currency ? (
                      <MoneyParts
                        amount={Math.abs(row.amount)}
                        currency={row.currency}
                        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                      />
                    ) : (
                      'Not detected'
                    )}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] text-zinc-500">Received</dt>
                  <dd className="mt-0.5 text-sm font-medium text-zinc-800">
                    {row.settled_amount !== null &&
                    row.settled_amount !== undefined &&
                    row.settled_currency ? (
                      <MoneyParts
                        amount={Math.abs(row.settled_amount)}
                        currency={row.settled_currency}
                        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                      />
                    ) : (
                      'Not detected'
                    )}
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="whitespace-nowrap text-lg font-medium text-zinc-950">
                {row.amount !== null && row.amount !== undefined && row.currency ? (
                  <MoneyParts
                    amount={row.amount}
                    currency={row.currency}
                    options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  />
                ) : (
                  'Amount not detected'
                )}
              </p>
            )}
          </div>
          <p className="min-w-0 text-xs text-zinc-500">{formatDate(row.date)}</p>
          <div className="justify-self-end">
            <ConfidenceMeter
              level={confidenceLevel(row.confidence)}
              percent={percent}
              title={`${percent}% confidence`}
              aria-label={`${percent}% confidence`}
            />
          </div>
        </div>

        <section className="border-b border-zinc-100 py-5" aria-labelledby="csv-row-reason-title">
          <h3 id="csv-row-reason-title" className="text-xs font-medium text-zinc-900">
            {contextTitle}
          </h3>
          <ul className="mt-2 space-y-1.5 text-xs leading-5 text-zinc-600">
            {rowReasons(row).map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </section>

        <section className="py-5" aria-labelledby="csv-row-interpretation-title">
          <h3 id="csv-row-interpretation-title" className="text-xs font-medium text-zinc-900">
            Current interpretation
          </h3>
          <dl className="mt-3 border-y border-zinc-100 text-xs">
            {interpretationRows.map(([label, value]) => (
              <div
                key={label}
                className="grid grid-cols-[130px_minmax(0,1fr)] gap-4 border-b border-zinc-100 px-1 py-3 last:border-b-0"
              >
                <dt className="text-zinc-500">{label}</dt>
                <dd className="break-words font-medium text-zinc-800">{value}</dd>
              </div>
            ))}
          </dl>
        </section>

        {blockers.length > 0 ? (
          <section
            className="border-t border-zinc-100 py-5"
            aria-labelledby="csv-row-blockers-title"
          >
            <h3 id="csv-row-blockers-title" className="text-xs font-medium text-zinc-900">
              Include is unavailable
            </h3>
            <p className="mt-2 text-xs leading-5 text-zinc-600">
              This row is missing {blockers.join(', ')}. Correct the file setup and reanalyze before
              including it.
            </p>
            {canEditSetup ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-3"
                disabled={pending}
                onClick={onEditSetup}
              >
                Edit file setup
              </Button>
            ) : null}
          </section>
        ) : null}
      </div>

      <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-zinc-100 px-6 py-3 lg:px-8">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={pending || row.decision === 'exclude'}
          onClick={() => onDecision('exclude')}
        >
          {row.decision === 'exclude' ? 'Row excluded' : 'Exclude row'}
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={pending || row.decision === 'include' || blockers.length > 0}
          onClick={() => onDecision('include')}
        >
          {pending ? 'Saving…' : row.decision === 'include' ? 'Row included' : 'Include row'}
        </Button>
      </footer>
    </motion.div>
  )
}

function FileSetup({
  session,
  rawHeaders,
  questionAnswers,
  mappingEdits,
  pending,
  required,
  onQuestionChange,
  onMappingChange,
  onCancel,
  onSubmit,
}: {
  session: CsvImportSession
  rawHeaders: string[]
  questionAnswers: Record<string, string>
  mappingEdits: Partial<Record<CsvImportCanonicalField, string>>
  pending: boolean
  required: boolean
  onQuestionChange: (id: string, value: string) => void
  onMappingChange: (field: CsvImportCanonicalField, value: string) => void
  onCancel: () => void
  onSubmit: () => void
}) {
  const questions = (session.questions ?? []).filter((question) => question.id !== 'rows')
  const answerableQuestions = questions.filter(
    (question) => optionsForQuestion(question, rawHeaders).length > 0
  )
  const reviewOnlyQuestions = questions.filter(
    (question) => optionsForQuestion(question, rawHeaders).length === 0
  )
  const allQuestionsAnswered = answerableQuestions.every((question) =>
    Boolean(questionAnswers[question.id])
  )
  const hasMappingEdits = Object.keys(mappingEdits).length > 0
  const canSubmit =
    Boolean(session.mapping) && allQuestionsAnswered && (questions.length > 0 || hasMappingEdits)
  const mappedCanonicalFields = new Set(
    (session.mapping?.fields ?? []).map((field) => field.canonical_field)
  )
  const optionalFxFields = FX_MAPPING_FIELDS.filter((field) => !mappedCanonicalFields.has(field))

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6 lg:px-8">
        <div className="max-w-4xl">
          <p className="text-[10px] font-medium text-zinc-400">File setup</p>
          <h2 className="mt-1 text-xl font-medium tracking-[-0.025em] text-zinc-950">
            Resolve the file structure first
          </h2>
          <p className="mt-2 max-w-2xl text-xs leading-5 text-zinc-500">
            Correct the source columns below before deciding individual rows. Reanalysis rebuilds
            the preview and recalculates row decisions.
          </p>

          {answerableQuestions.length > 0 ? (
            <section className="mt-6" aria-labelledby="csv-setup-questions-title">
              <h3 id="csv-setup-questions-title" className="text-xs font-medium text-zinc-900">
                Required answers
              </h3>
              <div className="mt-3 divide-y divide-zinc-100 border-y border-zinc-100">
                {answerableQuestions.map((question) => (
                  <label
                    key={question.id}
                    className="grid gap-2 py-4 sm:grid-cols-[minmax(0,1fr)_260px] sm:items-center sm:gap-8"
                  >
                    <span className="text-xs leading-5 text-zinc-700">{question.prompt}</span>
                    <select
                      aria-label={question.prompt}
                      value={questionAnswers[question.id] ?? ''}
                      disabled={pending}
                      onChange={(event) => onQuestionChange(question.id, event.target.value)}
                      className="h-8 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800 outline-none transition-[border-color,box-shadow] duration-150 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200"
                    >
                      <option value="">Choose an answer</option>
                      {optionsForQuestion(question, rawHeaders).map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
            </section>
          ) : null}

          {reviewOnlyQuestions.length > 0 ? (
            <section className="mt-6" aria-labelledby="csv-setup-review-title">
              <h3 id="csv-setup-review-title" className="text-xs font-medium text-zinc-900">
                Mapping review required
              </h3>
              <div className="mt-3 divide-y divide-zinc-100 border-y border-zinc-100">
                {reviewOnlyQuestions.map((question) => (
                  <p key={question.id} className="py-4 text-xs leading-5 text-zinc-700">
                    {question.prompt}
                  </p>
                ))}
              </div>
              <p className="mt-2 text-[10px] leading-4 text-zinc-500">
                Review the column mapping below, then run reanalysis to rebuild the row queue.
              </p>
            </section>
          ) : null}

          {session.mapping?.requires_historical_fx_input && optionalFxFields.length > 0 ? (
            <section className="mt-6" aria-labelledby="csv-fx-mapping-title">
              <h3 id="csv-fx-mapping-title" className="text-xs font-medium text-zinc-900">
                FX settlement
              </h3>
              <div className="mt-3 divide-y divide-zinc-100 border-y border-zinc-100">
                {optionalFxFields.map((field) => (
                  <label
                    key={field}
                    className="grid gap-2 py-3 sm:grid-cols-[180px_minmax(0,1fr)] sm:items-center sm:gap-8"
                  >
                    <span className="text-xs font-medium text-zinc-700">{FIELD_LABELS[field]}</span>
                    <select
                      aria-label={`Source column for ${FIELD_LABELS[field]}`}
                      value={mappingEdits[field] ?? ''}
                      disabled={pending}
                      onChange={(event) => onMappingChange(field, event.target.value)}
                      className="h-8 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800 outline-none transition-[border-color,box-shadow] duration-150 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200"
                    >
                      <option value="">Not mapped</option>
                      {rawHeaders.map((header) => (
                        <option key={header} value={header}>
                          {header}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
            </section>
          ) : null}

          {session.mapping?.fields.length ? (
            <section className="mt-6" aria-labelledby="csv-column-mapping-title">
              <h3 id="csv-column-mapping-title" className="text-xs font-medium text-zinc-900">
                Column mapping
              </h3>
              <div className="mt-3 divide-y divide-zinc-100 border-y border-zinc-100">
                {session.mapping.fields.map((field) => {
                  const debitCreditAmount =
                    field.canonical_field === 'amount' &&
                    (field.transformation === 'debit_credit' ||
                      session.mapping?.amount_direction === 'debit_credit') &&
                    field.source_columns.length >= 2
                  if (debitCreditAmount) {
                    return (
                      <div key="debit-credit-amount" className="divide-y divide-zinc-100">
                        {(
                          [
                            ['debit', 'Debit', field.source_columns[0]],
                            ['credit', 'Credit', field.source_columns[1]],
                          ] as const
                        ).map(([canonicalField, label, originalSource]) => (
                          <label
                            key={canonicalField}
                            className="grid gap-2 py-3 sm:grid-cols-[180px_minmax(0,1fr)] sm:items-center sm:gap-8"
                          >
                            <span className="text-xs font-medium text-zinc-700">{label}</span>
                            <select
                              aria-label={`Source column for ${label}`}
                              value={mappingEdits[canonicalField] ?? originalSource}
                              disabled={pending}
                              onChange={(event) =>
                                onMappingChange(canonicalField, event.target.value)
                              }
                              className="h-8 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800 outline-none transition-[border-color,box-shadow] duration-150 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200"
                            >
                              {Array.from(new Set([...rawHeaders, ...field.source_columns])).map(
                                (header) => (
                                  <option key={header} value={header}>
                                    {header}
                                  </option>
                                )
                              )}
                            </select>
                          </label>
                        ))}
                      </div>
                    )
                  }
                  const currentValue =
                    mappingEdits[field.canonical_field] ?? field.source_columns[0] ?? ''
                  const options = Array.from(new Set([...rawHeaders, ...field.source_columns]))
                  return (
                    <label
                      key={field.canonical_field}
                      className="grid gap-2 py-3 sm:grid-cols-[180px_minmax(0,1fr)] sm:items-center sm:gap-8"
                    >
                      <span className="text-xs font-medium text-zinc-700">
                        {FIELD_LABELS[field.canonical_field]}
                      </span>
                      <select
                        aria-label={`Source column for ${FIELD_LABELS[field.canonical_field]}`}
                        value={currentValue}
                        disabled={pending}
                        onChange={(event) =>
                          onMappingChange(field.canonical_field, event.target.value)
                        }
                        className="h-8 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800 outline-none transition-[border-color,box-shadow] duration-150 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200"
                      >
                        {options.map((header) => (
                          <option key={header} value={header}>
                            {header}
                          </option>
                        ))}
                      </select>
                    </label>
                  )
                })}
              </div>
            </section>
          ) : null}
        </div>
      </div>

      <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-zinc-100 px-6 py-3 lg:px-8">
        <p className="text-[10px] leading-4 text-zinc-500">
          Row decisions will be recalculated after reanalysis.
        </p>
        <div className="flex items-center gap-2">
          {!required ? (
            <Button type="button" variant="outline" size="sm" disabled={pending} onClick={onCancel}>
              Back to row review
            </Button>
          ) : null}
          <Button type="button" size="sm" disabled={!canSubmit || pending} onClick={onSubmit}>
            {pending ? 'Reanalyzing…' : 'Save setup and reanalyze'}
          </Button>
        </div>
      </footer>
    </div>
  )
}

function ConfirmSurface({
  session,
  error,
  pending,
  preview,
  previewLoading,
  previewError,
  onBack,
  onApprove,
  onRetryPreview,
}: {
  session: CsvImportSession
  error: string | null
  pending: boolean
  preview: CsvImportRowsResponse | null
  previewLoading: boolean
  previewError: string | null
  onBack: () => void
  onApprove: () => void
  onRetryPreview: () => void
}) {
  const previewRows = preview?.items ?? []
  const currencies = session.currencies ?? []
  const accountMatches = session.account_matches ?? []
  const accountLabels = Array.from(
    new Set(
      accountMatches.map(
        (match) => match.path?.join(' / ') || match.entity_name || match.source_value
      )
    )
  )
  const categoryLabels = Array.from(
    new Set(
      (session.category_matches ?? []).map(
        (match) => match.path?.join(' / ') || match.entity_name || match.source_value
      )
    )
  )
  const previewReady = Boolean(
    preview && preview.items.length > 0 && !previewLoading && !previewError
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto w-full max-w-4xl">
          <div
            data-testid="csv-confirm-card"
            className="divide-y divide-zinc-200 overflow-hidden rounded-[16px] border border-zinc-200 bg-white"
          >
            <section className="p-6" aria-label="Import facts">
              <dl className="divide-y divide-zinc-100 text-xs">
                <div className="grid gap-1 py-3 sm:grid-cols-[160px_minmax(0,1fr)] sm:gap-8">
                  <dt className="text-zinc-500">File</dt>
                  <dd className="break-words font-medium text-zinc-900">{session.filename}</dd>
                </div>
                <div className="grid gap-1 py-3 sm:grid-cols-[160px_minmax(0,1fr)] sm:gap-8">
                  <dt className="text-zinc-500">Date range</dt>
                  <dd className="break-words font-medium text-zinc-900">
                    {formatDateRange(session)}
                  </dd>
                </div>
                <div className="grid gap-1 py-3 sm:grid-cols-[160px_minmax(0,1fr)] sm:gap-8">
                  <dt className="text-zinc-500">Currencies</dt>
                  <dd className="break-words font-medium text-zinc-900">
                    {currencies.length ? currencies.join(', ') : 'Not detected'}
                  </dd>
                </div>
                <div className="grid gap-1 py-3 sm:grid-cols-[160px_minmax(0,1fr)] sm:gap-8">
                  <dt className="text-zinc-500">Accounts</dt>
                  <dd className="break-words font-medium text-zinc-900">
                    {accountLabels.length ? accountLabels.join('; ') : 'Not detected'}
                  </dd>
                </div>
                <div className="grid gap-1 py-3 sm:grid-cols-[160px_minmax(0,1fr)] sm:gap-8">
                  <dt className="text-zinc-500">Categories</dt>
                  <dd className="break-words font-medium text-zinc-900">
                    {categoryLabels.length ? categoryLabels.join('; ') : 'Not detected'}
                  </dd>
                </div>
              </dl>
            </section>
            <dl className="grid grid-cols-2 sm:grid-cols-4">
              {[
                ['Included', session.counts.included],
                ['Excluded', session.counts.excluded],
                ['Duplicates', session.counts.duplicates],
                ['Exceptions', session.counts.exceptions],
              ].map(([label, value], index) => (
                <div
                  key={label}
                  className={cn(
                    'px-6 py-5',
                    index >= 2 && 'border-t border-zinc-200 sm:border-t-0',
                    index > 0 && 'sm:border-l sm:border-zinc-200'
                  )}
                >
                  <dt className="text-[10px] text-zinc-500">{label}</dt>
                  <dd className="mt-1 text-lg font-medium tabular-nums text-zinc-950">
                    {Number(value).toLocaleString()}
                  </dd>
                </div>
              ))}
            </dl>
            <section className="p-6" aria-labelledby="csv-confirm-preview-title">
              <div className="flex flex-wrap items-end justify-between gap-2">
                <div>
                  <h3 id="csv-confirm-preview-title" className="text-xs font-medium text-zinc-900">
                    Included transaction preview
                  </h3>
                  <p className="mt-1 text-[10px] text-zinc-500">
                    First {Math.min(preview?.total ?? session.counts.included, 10).toLocaleString()}{' '}
                    of {session.counts.included.toLocaleString()} included rows
                  </p>
                </div>
                {previewLoading ? (
                  <output className="text-[10px] text-zinc-400">Loading preview…</output>
                ) : null}
              </div>
              {previewError ? (
                <div className="mt-3 border-t border-zinc-100 pt-3">
                  <p role="alert" className="text-xs text-red-600">
                    {previewError}
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="mt-2"
                    onClick={onRetryPreview}
                  >
                    Retry preview
                  </Button>
                </div>
              ) : previewLoading && !preview ? (
                <div
                  data-testid="csv-confirm-preview-skeleton"
                  className="mt-3 space-y-2 border-t border-zinc-100 pt-3"
                >
                  {[0, 1, 2].map((item) => (
                    <Skeleton key={item} className="h-8 w-full" />
                  ))}
                </div>
              ) : (
                <div className="mt-3 overflow-x-auto border-t border-zinc-100">
                  <table
                    className="w-full min-w-[760px] border-collapse text-xs"
                    aria-label="Included transaction preview"
                  >
                    <thead>
                      <tr className="border-b border-zinc-100 text-[10px] font-medium text-zinc-500">
                        <th scope="col" className="px-2 py-2 text-left">
                          Date
                        </th>
                        <th scope="col" className="px-2 py-2 text-left">
                          Description
                        </th>
                        <th scope="col" className="px-2 py-2 text-left">
                          Account / flow
                        </th>
                        <th scope="col" className="px-2 py-2 text-left">
                          Category
                        </th>
                        <th scope="col" className="px-2 py-2 text-right">
                          Amount
                        </th>
                        <th scope="col" className="px-2 py-2 text-right">
                          Confidence
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {previewRows.map((row) => {
                        const percent = confidencePercent(row.confidence)
                        return (
                          <tr key={row.id} className="border-b border-zinc-100 last:border-b-0">
                            <td className="whitespace-nowrap px-2 py-2 text-zinc-600">
                              {formatDate(row.date)}
                            </td>
                            <td className="max-w-56 px-2 py-2 font-medium text-zinc-900">
                              <span className="block truncate">{rowTitle(row)}</span>
                              {row.transaction_type === 'transfer' &&
                              row.semantic?.related_row_numbers.length ? (
                                <span className="mt-0.5 block truncate text-[10px] font-normal text-zinc-500">
                                  Related{' '}
                                  {row.semantic.related_row_numbers
                                    .map((rowNumber) => `row ${rowNumber}`)
                                    .join(', ')}
                                </span>
                              ) : null}
                            </td>
                            <td className="max-w-48 truncate px-2 py-2 text-zinc-600">
                              {row.transaction_type === 'transfer'
                                ? `${entityName(row.account)} → ${entityName(row.counter_account)}`
                                : entityName(row.account)}
                            </td>
                            <td className="max-w-48 truncate px-2 py-2 text-zinc-600">
                              {row.transaction_type === 'transfer' ? '—' : entityName(row.category)}
                            </td>
                            <td className="whitespace-nowrap px-2 py-2 text-right text-zinc-900">
                              {row.transaction_type === 'transfer' ? (
                                <span className="inline-flex flex-col items-end gap-0.5">
                                  <span>
                                    Sent{' '}
                                    {row.amount !== null &&
                                    row.amount !== undefined &&
                                    row.currency ? (
                                      <MoneyParts
                                        amount={Math.abs(row.amount)}
                                        currency={row.currency}
                                        options={{
                                          minimumFractionDigits: 2,
                                          maximumFractionDigits: 2,
                                        }}
                                      />
                                    ) : (
                                      '—'
                                    )}
                                  </span>
                                  <span className="text-[10px] text-zinc-500">
                                    Received{' '}
                                    {row.settled_amount !== null &&
                                    row.settled_amount !== undefined &&
                                    row.settled_currency ? (
                                      <MoneyParts
                                        amount={Math.abs(row.settled_amount)}
                                        currency={row.settled_currency}
                                        options={{
                                          minimumFractionDigits: 2,
                                          maximumFractionDigits: 2,
                                        }}
                                      />
                                    ) : (
                                      '—'
                                    )}
                                  </span>
                                </span>
                              ) : row.amount !== null &&
                                row.amount !== undefined &&
                                row.currency ? (
                                <MoneyParts
                                  amount={row.amount}
                                  currency={row.currency}
                                  options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                                />
                              ) : (
                                '—'
                              )}
                            </td>
                            <td className="px-2 py-2 text-right">
                              <ConfidenceMeter
                                level={confidenceLevel(row.confidence)}
                                percent={percent}
                                title={`${percent}% confidence`}
                                aria-label={`${percent}% confidence`}
                              />
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                  {!previewLoading && previewRows.length === 0 ? (
                    <p className="px-2 py-4 text-xs text-zinc-500">
                      No included rows were returned.
                    </p>
                  ) : null}
                </div>
              )}
            </section>
            {error ? (
              <p role="alert" className="p-6 text-xs text-red-600">
                {error}
              </p>
            ) : null}
          </div>
        </div>
      </div>
      <footer className="shrink-0 border-t border-zinc-200 bg-white px-8 py-3 lg:px-16">
        <div className="mx-auto flex w-full max-w-4xl items-center justify-end gap-2">
          <Button type="button" variant="outline" size="sm" disabled={pending} onClick={onBack}>
            Back to review
          </Button>
          <Button type="button" size="sm" disabled={pending || !previewReady} onClick={onApprove}>
            {pending ? 'Submitting…' : `Import ${transactionLabel(session.counts.included)}`}
          </Button>
        </div>
      </footer>
    </div>
  )
}

function CommittingSurface({
  handoffPending,
  reduceMotion,
}: {
  handoffPending: boolean
  reduceMotion: boolean
}) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center px-6 py-12 text-center">
      <div className="w-full max-w-xl">
        <CsvImportJourney
          status="committing"
          showStatusCopy={false}
          className="mx-auto max-w-md text-left"
        />
        <p className="sr-only" aria-live="polite" aria-atomic="true">
          {handoffPending ? 'Starting background import' : 'Import in progress'}
        </p>
        <progress
          aria-label="Background import progress"
          aria-valuetext={handoffPending ? 'Starting background import' : 'Import in progress'}
          className="sr-only"
        />
        <div
          aria-hidden="true"
          className="mx-auto mt-6 h-1 w-full max-w-md overflow-hidden rounded-full bg-zinc-100"
        >
          <motion.div
            className="h-full w-1/3 rounded-full bg-[#504B04]"
            initial={{ x: reduceMotion ? '0%' : '-100%' }}
            animate={{ x: reduceMotion ? '0%' : ['-100%', '300%'] }}
            transition={
              reduceMotion
                ? { duration: 0 }
                : { duration: 1.4, ease: [0.4, 0, 0.2, 1], repeat: Number.POSITIVE_INFINITY }
            }
          />
        </div>
      </div>
    </div>
  )
}

function ReceiptSurface({
  session,
  reduceMotion,
  proposalGroups,
  proposalPendingGroupId,
  proposalLoading,
  proposalError,
  onProposalGroupAction,
}: {
  session: CsvImportSession
  reduceMotion: boolean
  proposalGroups: ProposalGroupView[]
  proposalPendingGroupId: string | null
  proposalLoading: boolean
  proposalError: string | null
  onProposalGroupAction: (
    action: 'approve' | 'reject',
    groupId: string,
    version: number
  ) => Promise<void>
}) {
  const committed = session.counts.committed
  const hasProposalReview =
    proposalLoading ||
    proposalGroups.length > 0 ||
    Boolean(proposalError) ||
    Boolean(session.proposal_warnings?.length)
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-6 py-8 lg:px-8">
      <motion.div
        initial={{ opacity: 0, scale: reduceMotion ? 1 : 0.98 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: reduceMotion ? 0 : 0.2, ease: [0.2, 0, 0, 1] }}
        className="mx-auto w-full max-w-4xl"
      >
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={28}
          strokeWidth={1.5}
          className="text-zinc-500"
          aria-hidden
        />
        <h2 className="mt-4 text-2xl font-medium tracking-[-0.03em] text-zinc-950">
          {typeof committed === 'number'
            ? `${transactionLabel(committed)} imported`
            : 'Import complete'}
        </h2>
        <p className="mt-2 text-xs text-zinc-500">{session.filename}</p>
        <dl className="mt-6 grid grid-cols-2 border-y border-zinc-100">
          <div className="py-3 pr-4">
            <dt className="text-[10px] text-zinc-500">Excluded</dt>
            <dd className="mt-1 text-lg font-medium tabular-nums text-zinc-950">
              {session.counts.excluded.toLocaleString()}
            </dd>
          </div>
          <div className="border-l border-zinc-100 py-3 pl-4">
            <dt className="text-[10px] text-zinc-500">Duplicates</dt>
            <dd className="mt-1 text-lg font-medium tabular-nums text-zinc-950">
              {session.counts.duplicates.toLocaleString()}
            </dd>
          </div>
        </dl>
        {session.reconciliation_accounts?.length ? (
          <section
            className="mt-6 border-t border-zinc-100 pt-5"
            aria-labelledby="csv-reconcile-title"
          >
            <h3 id="csv-reconcile-title" className="text-xs font-medium text-zinc-900">
              Reconcile opening balances
            </h3>
            <div className="mt-3 flex flex-wrap gap-2">
              {session.reconciliation_accounts.map((account) => (
                <Button key={account.account_id} asChild variant="outline" size="sm">
                  <a href={`/accounts/${encodeURIComponent(account.account_id)}`}>
                    Reconcile {account.name}
                  </a>
                </Button>
              ))}
            </div>
          </section>
        ) : null}
        {hasProposalReview ? (
          <section
            className="mt-8 border-t border-zinc-100 pt-6"
            aria-labelledby="csv-recurring-review-title"
          >
            <div className="flex items-baseline justify-between gap-4">
              <h3 id="csv-recurring-review-title" className="text-sm font-medium text-zinc-950">
                Recurring items to review
              </h3>
              {proposalLoading ? (
                <output className="text-[10px] text-zinc-400">Loading…</output>
              ) : null}
            </div>
            {proposalError ? (
              <p className="mt-3 text-xs leading-5 text-red-700" role="alert">
                {proposalError}
              </p>
            ) : null}
            {session.proposal_warnings?.length ? (
              <ul className="mt-3 space-y-1 text-xs leading-5 text-zinc-600">
                {session.proposal_warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            ) : null}
            {proposalGroups.length > 0 ? (
              <div className="mt-4 space-y-4">
                {proposalGroups.map((group) => {
                  const pending = proposalPendingGroupId === group.group_id
                  return (
                    <div
                      key={group.group_id}
                      className={cn(pending && 'pointer-events-none opacity-60')}
                      aria-busy={pending}
                    >
                      <ToolPermissionCard
                        proposalGroup={group}
                        messageId={0}
                        canAct={group.status === 'pending' && !proposalPendingGroupId}
                        compactTransactionTable
                        onApproveProposalGroup={(_messageId, groupId, version) =>
                          onProposalGroupAction('approve', groupId, version)
                        }
                        onRejectProposalGroup={(_messageId, groupId, version) =>
                          onProposalGroupAction('reject', groupId, version)
                        }
                      />
                    </div>
                  )
                })}
              </div>
            ) : null}
          </section>
        ) : null}
        <div className="mt-6">
          <Button asChild size="sm">
            <a href="/transactions">
              View transactions
              <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
            </a>
          </Button>
        </div>
      </motion.div>
    </div>
  )
}

export function CsvImportReviewWorkspace({
  session,
  onSessionChange,
  pageSize = DEFAULT_PAGE_SIZE,
}: CsvImportReviewWorkspaceProps) {
  const reduceMotion = Boolean(useReducedMotion())
  const initialDecision: CsvImportRowDecision | 'all' =
    session.status === 'needs_input' ? 'pending' : 'all'
  const [data, setData] = useState<CsvImportRowsResponse | null>(null)
  const [initialLoading, setInitialLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [page, setPage] = useState(1)
  const [decision, setDecision] = useState<CsvImportRowDecision | 'all'>(initialDecision)
  const [confidence, setConfidence] = useState<CsvImportConfidenceBand | 'all'>('all')
  const [selectedRowId, setSelectedRowId] = useState<string | null>(null)
  const [currentVersion, setCurrentVersion] = useState(session.version)
  const [pendingRowId, setPendingRowId] = useState<string | null>(null)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [requestNotice, setRequestNotice] = useState<string | null>(null)
  const [actionAnnouncement, setActionAnnouncement] = useState('')
  const [surface, setSurface] = useState<'review' | 'confirm'>('review')
  const [approvePending, setApprovePending] = useState(false)
  const [approvalSubmitted, setApprovalSubmitted] = useState(false)
  const [retryPending, setRetryPending] = useState(false)
  const [proposalGroups, setProposalGroups] = useState<ProposalGroupView[]>([])
  const [proposalPendingGroupId, setProposalPendingGroupId] = useState<string | null>(null)
  const [proposalLoading, setProposalLoading] = useState(false)
  const [proposalError, setProposalError] = useState<string | null>(null)
  const [confirmPreview, setConfirmPreview] = useState<CsvImportRowsResponse | null>(null)
  const [confirmPreviewLoading, setConfirmPreviewLoading] = useState(false)
  const [confirmPreviewError, setConfirmPreviewError] = useState<string | null>(null)
  const [confirmPreviewNonce, setConfirmPreviewNonce] = useState(0)
  const [rowsRefreshNonce, setRowsRefreshNonce] = useState(0)
  const [showSetup, setShowSetup] = useState(false)
  const [setupPending, setSetupPending] = useState(false)
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>(
    () => session.mapping?.answers ?? {}
  )
  const [mappingEdits, setMappingEdits] = useState<
    Partial<Record<CsvImportCanonicalField, string>>
  >({})
  const hasLoadedRowsRef = useRef(false)
  const approvalKeysRef = useRef(new Map<string, string>())
  const committedProposalRefreshesRef = useRef(new Set<string>())
  const onSessionChangeRef = useRef(onSessionChange)
  const queueButtonRefs = useRef(new Map<string, HTMLButtonElement>())

  const actionableQuestions = useMemo(
    () => (session.questions ?? []).filter((question) => question.id !== 'rows'),
    [session.questions]
  )
  const setupRequired = session.status === 'needs_input' && actionableQuestions.length > 0
  const selectedRow = data?.items.find((row) => row.id === selectedRowId) ?? null
  const totalPages = Math.max(1, data?.pages ?? 1)
  const pendingCount =
    decision === 'pending' && data
      ? data.total
      : Math.max(0, session.counts.total - session.counts.included - session.counts.excluded)
  const canApprove =
    session.status === 'ready' &&
    session.counts.included > 0 &&
    (!session.allowed_actions || session.allowed_actions.includes('approve'))
  const proposalGroupReferenceCount = session.proposal_groups?.length ?? 0
  const proposalWarningCount = session.proposal_warnings?.length ?? 0
  const localCommitting = approvalSubmitted && session.status === 'ready'
  const effectiveSurface =
    session.status === 'committed'
      ? 'committed'
      : session.status === 'committing' || localCommitting
        ? 'committing'
        : surface

  const rawHeaders = useMemo(() => {
    const values = new Set<string>()
    for (const row of data?.items ?? []) {
      for (const key of Object.keys(row.raw ?? {})) values.add(key)
    }
    for (const field of session.mapping?.fields ?? [])
      for (const source of field.source_columns) values.add(source)
    for (const question of session.questions ?? [])
      for (const option of question.options ?? []) values.add(option.value)
    return Array.from(values)
  }, [data?.items, session.mapping?.fields, session.questions])

  useEffect(() => {
    onSessionChangeRef.current = onSessionChange
  }, [onSessionChange])

  useEffect(() => {
    setData(null)
    hasLoadedRowsRef.current = false
    setPage(1)
    setDecision(session.status === 'needs_input' ? 'pending' : 'all')
    setConfidence('all')
    setSelectedRowId(null)
    setSurface('review')
    setConfirmPreview(null)
    setConfirmPreviewError(null)
    setShowSetup(session.status === 'needs_input' && actionableQuestions.length > 0)
    setRequestError(null)
    setRequestNotice(null)
    setProposalGroups([])
    setProposalPendingGroupId(null)
    setProposalLoading(false)
    setProposalError(null)
  }, [session.id])

  useEffect(() => {
    setCurrentVersion(session.version)
  }, [session.version])

  useEffect(() => {
    setQuestionAnswers(session.mapping?.answers ?? {})
    setMappingEdits({})
    if (session.status === 'needs_input' && actionableQuestions.length > 0) setShowSetup(true)
  }, [actionableQuestions.length, session.mapping?.answers, session.status, session.version])

  useEffect(() => {
    setApprovalSubmitted(session.status !== 'ready')
  }, [session.id, session.status])

  useEffect(() => {
    const references = session.proposal_groups ?? []
    if (session.status !== 'committed' || references.length === 0) {
      setProposalGroups([])
      setProposalLoading(false)
      setProposalError(null)
      return
    }

    let active = true
    setProposalLoading(true)
    setProposalError(null)
    Promise.allSettled(references.map((reference) => getCsvImportProposalGroup(reference.group_id)))
      .then((results) => {
        if (!active) return
        const groups = results.flatMap((result) =>
          result.status === 'fulfilled' ? [result.value] : []
        )
        setProposalGroups(groups)
        if (groups.length !== references.length) {
          setProposalError('Some recurring-item reviews could not be loaded. Refresh to try again.')
        }
      })
      .finally(() => {
        if (active) setProposalLoading(false)
      })

    return () => {
      active = false
    }
  }, [session.proposal_groups, session.status])

  useEffect(() => {
    if (
      session.status !== 'committed' ||
      proposalGroupReferenceCount > 0 ||
      proposalWarningCount > 0 ||
      committedProposalRefreshesRef.current.has(session.id)
    ) {
      return
    }

    committedProposalRefreshesRef.current.add(session.id)
    const controller = new AbortController()
    const delays = [750, 1500, 3000]
    let attempt = 0
    let completed = false
    let timeout: number | undefined

    const scheduleRefresh = () => {
      timeout = window.setTimeout(
        async () => {
          attempt += 1
          try {
            const latest = await getCsvImport(session.id, controller.signal)
            if (controller.signal.aborted) return
            const proposalsReady =
              (latest.proposal_groups?.length ?? 0) > 0 ||
              (latest.proposal_warnings?.length ?? 0) > 0
            if (proposalsReady || attempt >= delays.length) {
              completed = true
              onSessionChangeRef.current(latest)
              return
            }
          } catch {
            if (controller.signal.aborted) return
          }
          scheduleRefresh()
        },
        delays[Math.min(attempt, delays.length - 1)]
      )
    }

    scheduleRefresh()
    return () => {
      controller.abort()
      if (timeout !== undefined) window.clearTimeout(timeout)
      if (!completed) committedProposalRefreshesRef.current.delete(session.id)
    }
  }, [proposalGroupReferenceCount, proposalWarningCount, session.id, session.status])

  useEffect(() => {
    if (!POLLING_STATUSES.has(session.status)) return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      getCsvImport(session.id, controller.signal)
        .then(onSessionChange)
        .catch(() => undefined)
    }, 1500)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [onSessionChange, session.id, session.status])

  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) return
    const controller = new AbortController()
    const firstLoad = !hasLoadedRowsRef.current
    if (firstLoad) setInitialLoading(true)
    else setRefreshing(true)
    setRequestError(null)

    getCsvImportRows(
      session.id,
      { page, page_size: pageSize, decision, confidence },
      controller.signal
    )
      .then((response) => {
        hasLoadedRowsRef.current = true
        setData(response)
        setSelectedRowId((current) =>
          response.items.some((row) => row.id === current)
            ? current
            : (response.items[0]?.id ?? null)
        )
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setRequestError(error instanceof Error ? error.message : 'Unable to load import rows')
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setInitialLoading(false)
          setRefreshing(false)
        }
      })
    return () => controller.abort()
  }, [confidence, decision, page, pageSize, rowsRefreshNonce, session.id, session.status])

  useEffect(() => {
    if (surface !== 'confirm' || session.status !== 'ready') return
    const controller = new AbortController()
    setConfirmPreviewLoading(true)
    setConfirmPreviewError(null)
    getCsvImportRows(session.id, { page: 1, page_size: 10, decision: 'include' }, controller.signal)
      .then(setConfirmPreview)
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setConfirmPreviewError(
            error instanceof Error ? error.message : 'Unable to load included-row preview'
          )
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setConfirmPreviewLoading(false)
      })
    return () => controller.abort()
  }, [confirmPreviewNonce, session.id, session.status, surface])

  const synchronizeAfterConflict = async (error: unknown): Promise<boolean> => {
    if (!(error instanceof ApiError) || error.status !== 409) return false
    try {
      const latest = await getCsvImport(session.id)
      setCurrentVersion(latest.version)
      setSurface('review')
      setConfirmPreview(null)
      setConfirmPreviewError(null)
      setApprovalSubmitted(latest.status !== 'ready')
      setRowsRefreshNonce((current) => current + 1)
      setRequestError(null)
      setRequestNotice('This import changed elsewhere. The latest version is now loaded.')
      setActionAnnouncement('Latest CSV import version loaded.')
      onSessionChange(latest)
    } catch {
      setRequestError('This import changed elsewhere. Reload it before trying again.')
    }
    return true
  }

  const handleDecision = async (nextDecision: 'include' | 'exclude') => {
    if (!selectedRow || pendingRowId || refreshing) return
    const row = selectedRow
    const currentData = data
    setPendingRowId(row.id)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await updateCsvImportRowDecisions(session.id, {
        version: currentVersion,
        decisions: [{ row_id: row.id, decision: nextDecision }],
      })
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)

      if (currentData) {
        const index = currentData.items.findIndex((item) => item.id === row.id)
        const staysInFilter = decision === 'all' || decision === nextDecision
        const items = staysInFilter
          ? currentData.items.map((item) =>
              item.id === row.id ? { ...item, decision: nextDecision } : item
            )
          : currentData.items.filter((item) => item.id !== row.id)
        const nextIndex = staysInFilter
          ? Math.min(index + 1, items.length - 1)
          : Math.min(index, items.length - 1)
        const nextId = nextIndex >= 0 ? (items[nextIndex]?.id ?? null) : null
        const nextTotal = staysInFilter ? currentData.total : Math.max(0, currentData.total - 1)
        const nextPages = Math.max(1, Math.ceil(nextTotal / pageSize))
        setData({
          ...currentData,
          page: Math.min(currentData.page, nextPages),
          items,
          total: nextTotal,
          pages: nextPages,
        })
        if (page > nextPages) setPage(nextPages)
        setSelectedRowId(nextId)
        setActionAnnouncement(
          `Row ${row.row_number} ${nextDecision === 'include' ? 'included' : 'excluded'}. ${nextTotal.toLocaleString()} remaining.`
        )
        if (nextId) window.requestAnimationFrame(() => queueButtonRefs.current.get(nextId)?.focus())
      }
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to update this row')
      }
    } finally {
      setPendingRowId(null)
    }
  }

  const handleSetupSubmit = async () => {
    if (!session.mapping || setupPending) return
    setSetupPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const nextMapping: CsvImportMapping = {
        ...session.mapping,
        fields: fieldsForMappingUpdate(session.mapping, mappingEdits),
        answers: { ...(session.mapping.answers ?? {}) },
      }
      for (const question of actionableQuestions) {
        const answer = questionAnswers[question.id]
        if (!answer) continue
        if (question.id === 'default_account') nextMapping.default_account_id = answer
        else if (MAPPABLE_QUESTION_IDS.has(question.id as CsvImportCanonicalField)) {
          const canonicalField = question.id as CsvImportCanonicalField
          nextMapping.fields = [
            ...nextMapping.fields.filter((field) => field.canonical_field !== canonicalField),
            {
              canonical_field: canonicalField,
              source_columns: [answer],
              transformation: mappingTransformation(canonicalField),
              confidence: 1,
            },
          ]
        } else nextMapping.answers = { ...nextMapping.answers, [question.id]: answer }
      }
      const saved = await updateCsvImportMapping(session.id, {
        version: currentVersion,
        mapping: nextMapping,
      })
      const queued = await reanalyzeCsvImport(session.id, saved.version)
      setCurrentVersion(queued.version)
      setData(null)
      hasLoadedRowsRef.current = false
      setShowSetup(false)
      onSessionChange(queued)
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to save file setup')
      }
    } finally {
      setSetupPending(false)
    }
  }

  const handleApprove = async () => {
    if (!canApprove || approvePending || approvalSubmitted) return
    setApprovePending(true)
    setApprovalSubmitted(true)
    setRequestError(null)
    setRequestNotice(null)
    setActionAnnouncement('Starting background import.')
    const keyId = `${session.id}:${currentVersion}`
    let approvalKey = approvalKeysRef.current.get(keyId)
    if (!approvalKey) {
      approvalKey = createApprovalKey(session.id, currentVersion)
      approvalKeysRef.current.set(keyId, approvalKey)
    }
    try {
      const updatedSession = await approveCsvImport(session.id, {
        version: currentVersion,
        idempotency_key: approvalKey,
      })
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)
    } catch (error: unknown) {
      setApprovalSubmitted(false)
      setSurface('confirm')
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to approve this import')
      }
    } finally {
      setApprovePending(false)
    }
  }

  const handleRetry = async () => {
    if (retryPending) return
    setRetryPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await retryCsvImport(session.id)
      onSessionChange(updatedSession)
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to retry this import')
      }
    } finally {
      setRetryPending(false)
    }
  }

  const replaceProposalGroup = (next: ProposalGroupView) => {
    setProposalGroups((current) =>
      current.map((group) => (group.group_id === next.group_id ? next : group))
    )
  }

  const handleProposalGroupAction = async (
    action: 'approve' | 'reject',
    groupId: string,
    version: number
  ) => {
    if (proposalPendingGroupId) return
    setProposalPendingGroupId(groupId)
    setProposalError(null)
    try {
      const next =
        action === 'approve'
          ? await approveCsvImportProposalGroup(groupId, version)
          : await rejectCsvImportProposalGroup(groupId, version)
      replaceProposalGroup(next)
      setActionAnnouncement(
        action === 'approve' ? 'Recurring item approved.' : 'Recurring item dismissed.'
      )
    } catch (error: unknown) {
      try {
        replaceProposalGroup(await getCsvImportProposalGroup(groupId))
      } catch {
        // Keep the original action error when synchronizing the proposal also fails.
      }
      setProposalError(
        error instanceof Error ? error.message : `Unable to ${action} this recurring item`
      )
    } finally {
      setProposalPendingGroupId(null)
    }
  }

  const workspaceTitle =
    effectiveSurface === 'confirm'
      ? 'Confirm CSV import'
      : effectiveSurface === 'committing'
        ? localCommitting && approvePending
          ? 'Starting background import'
          : 'Importing transactions'
        : effectiveSurface === 'committed'
          ? 'Import receipt'
          : 'Review CSV import'
  const workspaceDescription =
    effectiveSurface === 'review'
      ? 'Resolve required file setup and row decisions before posting anything to the ledger.'
      : effectiveSurface === 'confirm'
        ? 'Review the final facts before posting this batch.'
        : effectiveSurface === 'committing'
          ? localCommitting && approvePending
            ? 'Sending the approved batch to the background queue.'
            : `${transactionLabel(session.counts.included)} ${session.counts.included === 1 ? 'is' : 'are'} continuing in the background.`
          : 'The ledger returned a durable result for this import.'

  return (
    <section
      aria-labelledby="csv-review-workspace-title"
      className="flex h-full min-h-0 w-full flex-1 flex-col bg-white"
    >
      <WorkspaceHeader
        title={workspaceTitle}
        description={workspaceDescription}
        session={session}
      />
      <p className="sr-only" aria-live="polite" aria-atomic="true">
        {actionAnnouncement}
      </p>

      {session.status === 'failed' ? (
        <div className="flex min-h-0 flex-1 items-center justify-center px-6 py-12 text-center">
          <div className="max-w-xl">
            <HugeiconsIcon
              icon={AlertCircleIcon}
              size={24}
              strokeWidth={1.5}
              className="mx-auto text-red-600"
              aria-hidden
            />
            <h2 className="mt-4 text-xl font-medium text-zinc-950">Import paused</h2>
            <p role="alert" className="mt-2 text-xs leading-5 text-zinc-600">
              {userFacingImportFailure(requestError || session.error)}
            </p>
            <Button
              type="button"
              size="sm"
              className="mt-5"
              disabled={retryPending}
              onClick={handleRetry}
            >
              {retryPending ? 'Retrying…' : 'Retry analysis'}
            </Button>
          </div>
        </div>
      ) : effectiveSurface === 'committing' ? (
        <CommittingSurface
          handoffPending={localCommitting && approvePending}
          reduceMotion={reduceMotion}
        />
      ) : effectiveSurface === 'committed' ? (
        <ReceiptSurface
          session={session}
          reduceMotion={reduceMotion}
          proposalGroups={proposalGroups}
          proposalPendingGroupId={proposalPendingGroupId}
          proposalLoading={proposalLoading}
          proposalError={proposalError}
          onProposalGroupAction={handleProposalGroupAction}
        />
      ) : effectiveSurface === 'confirm' ? (
        <ConfirmSurface
          session={session}
          error={requestError}
          pending={approvePending}
          preview={confirmPreview}
          previewLoading={confirmPreviewLoading}
          previewError={confirmPreviewError}
          onBack={() => {
            setRequestError(null)
            setSurface('review')
          }}
          onApprove={handleApprove}
          onRetryPreview={() => setConfirmPreviewNonce((current) => current + 1)}
        />
      ) : showSetup || setupRequired ? (
        <FileSetup
          session={session}
          rawHeaders={rawHeaders}
          questionAnswers={questionAnswers}
          mappingEdits={mappingEdits}
          pending={setupPending}
          required={setupRequired}
          onQuestionChange={(id, value) =>
            setQuestionAnswers((current) => ({ ...current, [id]: value }))
          }
          onMappingChange={(field, value) =>
            setMappingEdits((current) => ({ ...current, [field]: value }))
          }
          onCancel={() => setShowSetup(false)}
          onSubmit={handleSetupSubmit}
        />
      ) : REVIEW_STATUSES.has(session.status) ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-zinc-100 px-6 py-3 lg:px-8">
            <div>
              <p className="text-xs font-medium text-zinc-900">Review queue</p>
              <p className="mt-0.5 text-[10px] tabular-nums text-zinc-500">
                {pendingCount.toLocaleString()} pending · {session.counts.included.toLocaleString()}{' '}
                included
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {session.mapping?.fields.length ? (
                <Button type="button" variant="ghost" size="sm" onClick={() => setShowSetup(true)}>
                  File setup
                </Button>
              ) : null}
              <select
                aria-label="Decision filter"
                value={decision}
                onChange={(event) => {
                  setDecision(event.target.value as CsvImportRowDecision | 'all')
                  setPage(1)
                }}
                className="h-7 rounded-lg border border-zinc-200 bg-white px-2 text-[11px] text-zinc-700 outline-none focus-visible:ring-2 focus-visible:ring-zinc-200"
              >
                <option value="pending">Pending</option>
                <option value="all">All rows</option>
                <option value="include">Included</option>
                <option value="exclude">Excluded</option>
              </select>
              <select
                aria-label="Confidence filter"
                value={confidence}
                onChange={(event) => {
                  setConfidence(event.target.value as CsvImportConfidenceBand | 'all')
                  setPage(1)
                }}
                className="h-7 rounded-lg border border-zinc-200 bg-white px-2 text-[11px] text-zinc-700 outline-none focus-visible:ring-2 focus-visible:ring-zinc-200"
              >
                <option value="all">All confidence</option>
                <option value="high">High confidence</option>
                <option value="medium">Medium confidence</option>
                <option value="low">Low confidence</option>
              </select>
              {refreshing ? (
                <output className="text-[10px] text-zinc-400">Updating rows…</output>
              ) : null}
            </div>
          </div>

          {requestError ? (
            <p
              role="alert"
              className="shrink-0 border-b border-zinc-100 px-6 py-2 text-xs text-red-600 lg:px-8"
            >
              {requestError}
            </p>
          ) : null}
          {requestNotice ? (
            <output className="block shrink-0 border-b border-zinc-100 px-6 py-2 text-xs text-zinc-600 lg:px-8">
              {requestNotice}
            </output>
          ) : null}
          <div className="grid min-h-0 flex-1 grid-rows-[minmax(240px,0.9fr)_minmax(0,1.1fr)] xl:grid-cols-[minmax(0,1fr)_clamp(420px,35%,520px)] xl:grid-rows-1">
            <div className="flex min-h-0 flex-col overflow-hidden">
              <div className="min-h-0 flex-1 overflow-auto">
                {initialLoading && !data ? (
                  <InitialRowsSkeleton />
                ) : data ? (
                  <ReviewQueue
                    data={data}
                    selectedRowId={selectedRowId}
                    refreshing={refreshing}
                    onSelect={setSelectedRowId}
                    buttonRefs={queueButtonRefs}
                  />
                ) : null}
              </div>
              <div className="flex shrink-0 items-center justify-between border-t border-zinc-100 px-4 py-2.5">
                <p className="text-[10px] tabular-nums text-zinc-500">
                  Page {data?.page ?? page} of {totalPages}
                  {data
                    ? ` · ${data.total.toLocaleString()} ${data.total === 1 ? 'row' : 'rows'}`
                    : ''}
                </p>
                <div className="flex items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={page <= 1 || refreshing}
                    onClick={() => setPage((current) => Math.max(1, current - 1))}
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={page >= totalPages || refreshing}
                    onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
            <aside
              aria-label="Selected CSV row"
              className="flex min-h-0 flex-col border-t border-zinc-100 xl:border-l xl:border-t-0"
            >
              {selectedRow ? (
                <RowDetail
                  row={selectedRow}
                  pending={refreshing || pendingRowId === selectedRow.id}
                  reduceMotion={reduceMotion}
                  canEditSetup={Boolean(session.mapping)}
                  accountMatches={session.account_matches ?? []}
                  onDecision={handleDecision}
                  onEditSetup={() => setShowSetup(true)}
                />
              ) : (
                <div className="flex min-h-0 flex-1 items-center justify-center px-6 text-center">
                  <div>
                    <HugeiconsIcon
                      icon={CheckmarkCircle02Icon}
                      size={22}
                      strokeWidth={1.5}
                      className="mx-auto text-zinc-400"
                      aria-hidden
                    />
                    <p className="mt-3 text-sm font-medium text-zinc-800">Queue clear</p>
                    <p className="mt-1 text-xs text-zinc-500">No row is selected.</p>
                  </div>
                </div>
              )}
            </aside>
          </div>
          <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-zinc-100 px-6 py-3 lg:px-8">
            <p className="text-[10px] text-zinc-500">
              {canApprove
                ? `All required items are resolved · ${session.counts.included.toLocaleString()} included`
                : session.counts.included <= 0 && session.status === 'ready'
                  ? 'Choose at least one row to import.'
                  : `${pendingCount.toLocaleString()} pending rows remain`}
            </p>
            <Button
              type="button"
              size="sm"
              disabled={!canApprove || pendingRowId !== null}
              onClick={() => {
                setRequestError(null)
                setSurface('confirm')
              }}
            >
              Continue to confirm
              <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
            </Button>
          </footer>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center px-6 py-12">
          <div className="w-full max-w-xl">
            <CsvImportJourney status={session.status} />
            <h2 className="mt-7 text-xl font-medium text-zinc-950">Rebuilding the review queue</h2>
            <p className="mt-2 text-xs leading-5 text-zinc-500">
              Vestry is reading the updated file setup and recalculating row decisions.
            </p>
          </div>
        </div>
      )}
    </section>
  )
}
