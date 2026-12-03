import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import { useCategories } from '@/features/categories/hooks'
import { VestrySearchableSelection } from '@/components/ui/vestry-selection-menu'
import { moneyDisplayString } from '@/components/common/MoneyParts'
import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import {
  Cancel01Icon,
  CancelCircleIcon,
  CheckmarkCircle02Icon,
  Database01Icon,
  File02Icon,
  FilterMailIcon,
  SourceCodeIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import {
  approveCsvImport,
  approveCsvImportProposalGroup,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRows,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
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

const PAGE_SIZE = 50
const ROW_SKELETONS = Array.from({ length: 7 }, (_, index) => ({
  id: `row-skeleton-${index + 1}`,
  delay: index * 35,
}))

const FIELD_LABELS: Record<CsvImportCanonicalField, string> = {
  date: 'Date',
  description: 'Description',
  amount: 'Amount',
  settled_amount: 'Settled amount',
  settled_currency: 'Settled currency',
  executed_fx_rate: 'Executed FX rate',
  debit: 'Debit',
  credit: 'Credit',
  direction: 'Direction',
  currency: 'Currency',
  account: 'Account',
  category: 'Category',
  tags_source: 'Budget tag',
  merchant: 'Merchant',
  transaction_id: 'Transaction ID',
  balance: 'Balance',
}

export interface CsvImportWorkspaceProps {
  open: boolean
  session: CsvImportSession
  onOpenChange: (open: boolean) => void
  onSessionChange?: (session: CsvImportSession) => void
  pageSize?: number
}

function confidenceLabel(confidence?: number | null): string | null {
  if (confidence === null || confidence === undefined) return null
  return `${Math.round(confidence * 100)}%`
}

function formatRowDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('en-HK', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(date)
}

function formatAmount(amount?: string | null, currency?: string | null): string {
  if (amount === null || amount === undefined) return '—'
  return moneyDisplayString(amount, currency, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
}

function createApprovalKey(sessionId: string, version: number): string {
  const entropy =
    typeof globalThis.crypto?.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `csv-import-${sessionId}-${version}-${entropy}`
}

function formatDateRange(dateRange: CsvImportSession['date_range']): string {
  if (!dateRange) return 'Not detected'
  const start = formatRowDate(dateRange.start)
  const end = formatRowDate(dateRange.end)
  return start === end ? start : `${start} – ${end}`
}

function transactionLabel(count: number): string {
  return `${count.toLocaleString()} ${count === 1 ? 'transaction' : 'transactions'}`
}

function pendingTransactionCount(session: CsvImportSession): number {
  return Math.max(
    0,
    session.counts.pending ?? session.counts.included - (session.counts.committed ?? 0)
  )
}

function matchDestination(match: CsvImportEntityMatch): string {
  if (match.path?.length) return match.path.join(' / ')
  if (match.entity_name) return match.entity_name
  if (match.resolution === 'create') return 'Create new'
  return 'Unresolved'
}

function MatchList({
  title,
  matches,
  emptyLabel,
}: {
  title: string
  matches: CsvImportEntityMatch[]
  emptyLabel: string
}) {
  return (
    <section className="border-t border-warm-200/80 px-5 py-4" aria-label={title}>
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-[11px] font-semibold tracking-[-0.01em] text-foreground">{title}</h3>
        <span className="text-[10px] tabular-nums text-warm-400">{matches.length}</span>
      </div>

      {matches.length === 0 ? (
        <p className="mt-2 text-[10px] leading-4 text-warm-500">{emptyLabel}</p>
      ) : (
        <ul className="mt-2.5 space-y-1.5">
          {matches.slice(0, 4).map((match) => (
            <li
              key={`${match.source_value}:${match.entity_id || matchDestination(match)}`}
              className="rounded-[10px] border border-warm-200/70 bg-background px-2.5 py-2"
            >
              <div className="flex items-center gap-1.5 text-[10px] leading-4">
                <span className="min-w-0 flex-1 truncate text-warm-500" title={match.source_value}>
                  {match.source_value}
                </span>
                <HugeiconsIcon
                  icon={ArrowRight01Icon}
                  size={10}
                  strokeWidth={1.7}
                  className="shrink-0 text-warm-300"
                  aria-hidden
                />
                <span
                  className="min-w-0 flex-1 truncate font-medium text-strong"
                  title={matchDestination(match)}
                >
                  {matchDestination(match)}
                </span>
              </div>
              {match.confidence !== null && match.confidence !== undefined ? (
                <p className="mt-1 text-[9px] tabular-nums text-warm-400">
                  {confidenceLabel(match.confidence)} confidence
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function MappingSummary({ session }: { session: CsvImportSession }) {
  const fields = session.mapping?.fields ?? []

  return (
    <section className="px-5 py-4" aria-labelledby="mapping-summary-title">
      <div className="flex items-center gap-2">
        <HugeiconsIcon
          icon={SourceCodeIcon}
          size={13}
          strokeWidth={1.7}
          className="text-warm-500"
          aria-hidden
        />
        <h3
          id="mapping-summary-title"
          className="text-[11px] font-semibold tracking-[-0.01em] text-foreground"
        >
          Column mapping
        </h3>
      </div>

      {fields.length === 0 ? (
        <p className="mt-2.5 text-[10px] leading-4 text-warm-500">
          Mapping will appear after column analysis.
        </p>
      ) : (
        <dl className="mt-3 space-y-2">
          {fields.map((field) => (
            <div
              key={`${field.canonical_field}:${field.source_columns.join('|')}`}
              className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,0.75fr)] items-center gap-1.5 text-[10px]"
            >
              <dt className="truncate text-warm-500" title={field.source_columns.join(' + ')}>
                {field.source_columns.join(' + ')}
              </dt>
              <HugeiconsIcon
                icon={ArrowRight01Icon}
                size={10}
                strokeWidth={1.7}
                className="text-warm-300"
                aria-hidden
              />
              <dd className="truncate font-medium text-strong">
                {FIELD_LABELS[field.canonical_field]}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  )
}

function ClarificationPanel({
  questions,
  rawHeaders,
  answers,
  pending,
  onAnswerChange,
  onSubmit,
}: {
  questions: CsvImportQuestion[]
  rawHeaders: string[]
  answers: Record<string, string>
  pending: boolean
  onAnswerChange: (questionId: string, value: string) => void
  onSubmit: () => void
}) {
  if (questions.length === 0) return null
  const mappableFields = new Set([
    'date',
    'description',
    'amount',
    'currency',
    'account',
    'category',
    'tags_source',
    'transaction_id',
    'balance',
  ])
  const actionable = questions.filter(
    (question) => (question.options?.length ?? 0) > 0 || mappableFields.has(question.id)
  )

  return (
    <section className="border-b border-warm-200/80 bg-amber-soft/45 px-5 py-4">
      <div className="flex items-start gap-2.5">
        <HugeiconsIcon
          icon={Database01Icon}
          size={13}
          strokeWidth={1.7}
          className="mt-0.5 shrink-0 text-amber-ink"
          aria-hidden
        />
        <div className="min-w-0 flex-1">
          <h3 className="text-[11px] font-semibold text-foreground">Vestry needs your input</h3>
          <p className="mt-1 text-[10px] leading-4 text-warm-600">
            Answer the uncertain parts, then I’ll run the mapping again.
          </p>
        </div>
      </div>

      <div className="mt-3 space-y-3">
        {questions.map((question) => {
          const options =
            question.options && question.options.length > 0
              ? question.options
              : mappableFields.has(question.id)
                ? rawHeaders.map((header) => ({ value: header, label: header }))
                : []
          return (
            <div key={question.id}>
              <label
                htmlFor={`csv-question-${question.id}`}
                className="block text-[10px] leading-4 text-strong"
              >
                {question.prompt}
              </label>
              {options.length > 0 ? (
                <select
                  id={`csv-question-${question.id}`}
                  value={answers[question.id] ?? ''}
                  onChange={(event) => onAnswerChange(question.id, event.target.value)}
                  className="mt-1.5 h-8 w-full rounded-[9px] border border-warm-200 bg-background px-2 text-[10px] text-strong outline-none focus-visible:border-subtle focus-visible:ring-2 focus-visible:ring-border"
                >
                  <option value="">Choose an answer</option>
                  {options.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              ) : (
                <p className="mt-1 text-[9px] leading-4 text-warm-500">
                  Resolve the highlighted rows in the transaction preview.
                </p>
              )}
            </div>
          )
        })}
      </div>

      {actionable.length > 0 ? (
        <Button
          type="button"
          size="sm"
          className="mt-3 w-full"
          disabled={pending || actionable.some((question) => !answers[question.id])}
          onClick={onSubmit}
        >
          Apply answers and reanalyze
        </Button>
      ) : null}
    </section>
  )
}

function RowConfidence({ row }: { row: CsvImportRow }) {
  const tone =
    row.confidence >= 0.85
      ? 'bg-emerald-500'
      : row.confidence >= 0.65
        ? 'bg-amber-500'
        : 'bg-red-500'
  return (
    <span className="inline-flex items-center gap-1.5 text-[9px] tabular-nums text-warm-400">
      <span className={cn('size-1.5 rounded-full', tone)} aria-hidden />
      {Math.round(row.confidence * 100)}%
    </span>
  )
}

function FilterSelect({
  label,
  value,
  onChange,
  children,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  children: ReactNode
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className="h-7 max-w-36 rounded-[9px] border border-warm-200 bg-background px-2 text-[10px] text-strong outline-none transition-colors hover:border-warm-300 focus-visible:border-subtle focus-visible:ring-2 focus-visible:ring-border"
    >
      {children}
    </select>
  )
}

function RowsTable({
  data,
  loading,
  pendingRowId,
  onDecisionChange,
}: {
  data: CsvImportRowsResponse | null
  loading: boolean
  pendingRowId: string | null
  onDecisionChange: (row: CsvImportRow, decision: 'include' | 'exclude') => void
}) {
  if (loading) {
    return (
      <div className="space-y-1.5 p-3">
        <output className="sr-only">Loading import rows</output>
        {ROW_SKELETONS.map((skeleton) => (
          <div
            key={skeleton.id}
            className="h-14 animate-pulse rounded-[10px] bg-warm-100"
            style={{ animationDelay: `${skeleton.delay}ms` }}
          />
        ))}
      </div>
    )
  }

  if (!data || data.items.length === 0) {
    return (
      <div className="flex min-h-72 flex-col items-center justify-center px-6 text-center">
        <span className="flex size-10 items-center justify-center rounded-full border border-warm-200 bg-warm-50 text-warm-500">
          <HugeiconsIcon icon={Database01Icon} size={16} strokeWidth={1.7} aria-hidden />
        </span>
        <p className="mt-3 text-[12px] font-medium text-strong">No matching rows</p>
        <p className="mt-1 text-[10px] leading-4 text-warm-500">
          Change the filters or wait for analysis to finish.
        </p>
      </div>
    )
  }

  return (
    <Table className="min-w-[850px] table-fixed">
      <TableHeader className="sticky top-0 z-10 bg-surface-soft">
        <TableRow className="hover:bg-transparent">
          <TableHead className="h-9 w-14 px-3 text-[9px] font-medium text-warm-500">Row</TableHead>
          <TableHead className="h-9 w-28 px-3 text-[9px] font-medium text-warm-500">
            Date
          </TableHead>
          <TableHead className="h-9 px-3 text-[9px] font-medium text-warm-500">
            Description
          </TableHead>
          <TableHead className="h-9 w-36 px-3 text-[9px] font-medium text-warm-500">
            Account
          </TableHead>
          <TableHead className="h-9 w-36 px-3 text-[9px] font-medium text-warm-500">
            Category
          </TableHead>
          <TableHead className="h-9 w-28 px-3 text-right text-[9px] font-medium text-warm-500">
            Amount
          </TableHead>
          <TableHead className="h-9 w-12 px-2 text-right text-[9px] font-medium text-warm-500">
            <span className="sr-only">Decision</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.items.map((row) => (
          <TableRow
            key={row.id}
            className={cn(
              'h-14 border-warm-100 hover:bg-warm-50/80',
              row.decision === 'exclude' && 'bg-warm-50/60 opacity-60'
            )}
            style={{ contentVisibility: 'auto', containIntrinsicSize: '56px' }}
          >
            <TableCell className="px-3 py-2 text-[10px] tabular-nums text-warm-400">
              {row.row_number}
            </TableCell>
            <TableCell className="px-3 py-2 text-[10px] tabular-nums text-strong">
              {formatRowDate(row.date)}
            </TableCell>
            <TableCell className="px-3 py-2">
              <p className="truncate text-[11px] font-medium text-foreground">
                {row.description || 'Untitled transaction'}
              </p>
              <div className="mt-1 flex items-center gap-2">
                <RowConfidence row={row} />
                {row.duplicate_status !== 'none' ? (
                  <span className="rounded-full bg-amber-soft px-1.5 py-0.5 text-[9px] text-amber-ink">
                    {row.duplicate_status === 'exact' ? 'Exact duplicate' : 'Possible duplicate'}
                  </span>
                ) : null}
                {row.semantic ? (
                  <span
                    title={row.semantic.reason}
                    className={cn(
                      'rounded-full px-1.5 py-0.5 text-[9px]',
                      row.semantic.status === 'auto_resolved'
                        ? 'bg-blue-soft text-blue-ink'
                        : 'bg-amber-soft text-amber-ink'
                    )}
                  >
                    AI · {row.semantic.classification.replaceAll('_', ' ')}
                  </span>
                ) : null}
                {row.issues.length > 0 ? (
                  <span className="truncate text-[9px] text-red-ink">{row.issues[0]}</span>
                ) : null}
              </div>
            </TableCell>
            <TableCell className="truncate px-3 py-2 text-[10px] text-strong">
              {row.account?.name || 'Unresolved'}
            </TableCell>
            <TableCell className="truncate px-3 py-2 text-[10px] text-strong">
              {row.category?.name || 'Uncategorized'}
            </TableCell>
            <TableCell className="px-3 py-2 text-right text-[11px] font-medium tabular-nums text-foreground">
              {formatAmount(row.amount, row.currency)}
            </TableCell>
            <TableCell className="px-2 py-2 text-right">
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label={`${row.decision === 'include' ? 'Exclude' : 'Include'} row ${row.row_number}`}
                disabled={pendingRowId !== null}
                onClick={() =>
                  onDecisionChange(row, row.decision === 'include' ? 'exclude' : 'include')
                }
                className={cn(
                  'text-warm-400',
                  row.decision === 'include'
                    ? 'hover:bg-red-soft hover:text-red-ink'
                    : 'hover:bg-emerald-soft hover:text-emerald-ink'
                )}
              >
                <HugeiconsIcon
                  icon={row.decision === 'include' ? CancelCircleIcon : CheckmarkCircle02Icon}
                  size={13}
                  strokeWidth={1.7}
                  className={pendingRowId === row.id ? 'animate-pulse' : undefined}
                  aria-hidden
                />
              </Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export function CsvImportWorkspace({
  open,
  session,
  onOpenChange,
  onSessionChange,
  pageSize = PAGE_SIZE,
}: CsvImportWorkspaceProps) {
  const { data: categoryData } = useCategories()
  const [data, setData] = useState<CsvImportRowsResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [decision, setDecision] = useState<CsvImportRowDecision | 'all'>('all')
  const [confidence, setConfidence] = useState<CsvImportConfidenceBand | 'all'>('all')
  const [accountId, setAccountId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [currentVersion, setCurrentVersion] = useState(session.version)
  const [pendingRowId, setPendingRowId] = useState<string | null>(null)
  const [approvePending, setApprovePending] = useState(false)
  const [approvalSubmitted, setApprovalSubmitted] = useState(false)
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>({})
  const [questionPending, setQuestionPending] = useState(false)
  const [proposalGroups, setProposalGroups] = useState<ProposalGroupView[]>([])
  const [proposalPendingGroupId, setProposalPendingGroupId] = useState<string | null>(null)
  const [workspaceStep, setWorkspaceStep] = useState<'review' | 'confirm'>('review')
  const approvalKeysRef = useRef(new Map<string, string>())
  const committedRefreshesRef = useRef(new Set<string>())
  const onSessionChangeRef = useRef(onSessionChange)
  const shouldReduceMotion = Boolean(useReducedMotion())

  useEffect(() => {
    setPage(1)
    setDecision('all')
    setConfidence('all')
    setAccountId('')
    setCategoryId('')
    setWorkspaceStep('review')
  }, [session.id])

  useEffect(() => {
    onSessionChangeRef.current = onSessionChange
  }, [onSessionChange])

  useEffect(() => {
    setQuestionAnswers(session.mapping?.answers ?? {})
  }, [session.id, session.mapping?.answers])

  useEffect(() => {
    const references = session.proposal_groups ?? []
    if (!open || references.length === 0) {
      setProposalGroups([])
      return
    }
    let active = true
    Promise.all(references.map((reference) => getCsvImportProposalGroup(reference.group_id)))
      .then((groups) => {
        if (active) setProposalGroups(groups)
      })
      .catch((error: unknown) => {
        if (active) {
          setRequestError(
            error instanceof Error ? error.message : 'Unable to load recurring proposal cards'
          )
        }
      })
    return () => {
      active = false
    }
  }, [open, session.proposal_groups])

  useEffect(() => {
    setCurrentVersion(session.version)
    setWorkspaceStep('review')
  }, [session.version])

  useEffect(() => {
    setApprovalSubmitted(session.status !== 'ready')
  }, [session.id, session.status])

  useEffect(() => {
    if (!open || session.status !== 'committed' || !onSessionChangeRef.current) return
    const refreshKey = session.id
    if (committedRefreshesRef.current.has(refreshKey)) return

    committedRefreshesRef.current.add(refreshKey)
    const controller = new AbortController()
    let refreshStarted = false
    const timeout = window.setTimeout(() => {
      refreshStarted = true
      getCsvImport(session.id, controller.signal)
        .then((updatedSession) => onSessionChangeRef.current?.(updatedSession))
        .catch(() => {
          if (controller.signal.aborted) return
          // The receipt is already durable; this single follow-up refresh is best effort only.
        })
    }, 1000)

    return () => {
      window.clearTimeout(timeout)
      controller.abort()
      if (!refreshStarted) committedRefreshesRef.current.delete(refreshKey)
    }
  }, [open, session.id, session.status])

  useEffect(() => {
    if (!open || session.status === 'committing' || session.status === 'committed') return
    const controller = new AbortController()
    setLoading(true)
    setRequestError(null)

    getCsvImportRows(
      session.id,
      {
        page,
        page_size: pageSize,
        decision,
        confidence,
        account_id: accountId || undefined,
        category_id: categoryId || undefined,
      },
      controller.signal
    )
      .then(setData)
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setRequestError(error instanceof Error ? error.message : 'Unable to load import rows')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })

    return () => controller.abort()
  }, [
    accountId,
    categoryId,
    confidence,
    decision,
    open,
    page,
    pageSize,
    session.id,
    session.status,
  ])

  const accountMatches = session.account_matches ?? []
  const categoryMatches = session.category_matches ?? []
  const accountOptions = Array.from(
    new Map(
      accountMatches
        .filter((match) => match.entity_id)
        .map((match) => [match.entity_id as string, match.entity_name || match.source_value])
    )
  )
  const categoryOptions = Array.from(
    new Map(
      categoryMatches
        .filter((match) => match.entity_id)
        .map((match) => [match.entity_id as string, match.entity_name || match.source_value])
    )
  )
  const rawHeaders = Object.keys(data?.items[0]?.raw ?? {})
  const totalPages = Math.max(1, data?.pages ?? 1)
  const matchedAccountNames = Array.from(
    new Set(
      accountMatches.flatMap((match) => {
        if (match.resolution === 'unresolved') return []
        const name = match.entity_name?.trim() || match.path?.at(-1)?.trim()
        return name ? [name] : []
      })
    )
  )
  const proposalCount = (session.proposal_groups ?? []).reduce(
    (total, proposal) => total + proposal.item_count,
    0
  )
  const canApprove =
    session.status === 'ready' &&
    pendingTransactionCount(session) > 0 &&
    (!session.allowed_actions || session.allowed_actions.includes('approve'))
  const isCommitted = session.status === 'committed'
  const isCommitting =
    !isCommitted &&
    (approvePending ||
      session.status === 'committing' ||
      (approvalSubmitted && session.status === 'ready'))
  const surface = isCommitted ? 'committed' : isCommitting ? 'committing' : workspaceStep
  const closeBlocked = surface === 'committing'
  const surfaceVariants = {
    initial: { opacity: 0, x: shouldReduceMotion ? 0 : 8 },
    animate: {
      opacity: 1,
      x: 0,
      transition: {
        duration: shouldReduceMotion ? 0.12 : 0.2,
        ease: [0.2, 0, 0, 1] as const,
      },
    },
    exit: {
      opacity: 0,
      x: shouldReduceMotion ? 0 : 8,
      transition: {
        duration: shouldReduceMotion ? 0.12 : 0.14,
        ease: [0.4, 0, 1, 1] as const,
      },
    },
  }

  const handleDecisionChange = async (row: CsvImportRow, nextDecision: 'include' | 'exclude') => {
    if (pendingRowId) return
    setPendingRowId(row.id)
    setRequestError(null)
    try {
      const updatedSession = await updateCsvImportRowDecisions(session.id, {
        version: currentVersion,
        decisions: [{ row_id: row.id, decision: nextDecision }],
      })
      setCurrentVersion(updatedSession.version)
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((item) =>
                item.id === row.id ? { ...item, decision: nextDecision } : item
              ),
            }
          : current
      )
      onSessionChange?.(updatedSession)
    } catch (error: unknown) {
      setRequestError(error instanceof Error ? error.message : 'Unable to update this row')
    } finally {
      setPendingRowId(null)
    }
  }

  const handleApprove = async () => {
    if (workspaceStep !== 'confirm' || !canApprove || approvePending || approvalSubmitted) return
    setApprovePending(true)
    setRequestError(null)
    const approvalKeyId = `${session.id}:${currentVersion}`
    let approvalKey = approvalKeysRef.current.get(approvalKeyId)
    if (!approvalKey) {
      approvalKey = createApprovalKey(session.id, currentVersion)
      approvalKeysRef.current.set(approvalKeyId, approvalKey)
    }
    try {
      const updatedSession = await approveCsvImport(session.id, {
        version: currentVersion,
        idempotency_key: approvalKey,
      })
      setCurrentVersion(updatedSession.version)
      setApprovalSubmitted(true)
      onSessionChange?.(updatedSession)
    } catch (error: unknown) {
      setRequestError(error instanceof Error ? error.message : 'Unable to approve this import')
    } finally {
      setApprovePending(false)
    }
  }

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen && closeBlocked) return
    onOpenChange(nextOpen)
  }

  const handleQuestionSubmit = async () => {
    if (questionPending || !session.mapping) return
    setQuestionPending(true)
    setRequestError(null)
    try {
      const nextMapping: CsvImportMapping = {
        ...session.mapping,
        fields: [...session.mapping.fields],
        answers: { ...(session.mapping.answers ?? {}) },
      }
      const canonicalFields = new Set<CsvImportCanonicalField>([
        'date',
        'description',
        'amount',
        'currency',
        'account',
        'category',
        'tags_source',
        'transaction_id',
        'balance',
      ])
      for (const question of session.questions ?? []) {
        const answer = questionAnswers[question.id]
        if (!answer) continue
        if (question.id === 'default_account') {
          nextMapping.default_account_id = answer
        } else if (canonicalFields.has(question.id as CsvImportCanonicalField)) {
          const canonicalField = question.id as CsvImportCanonicalField
          nextMapping.fields = [
            ...nextMapping.fields.filter((field) => field.canonical_field !== canonicalField),
            {
              canonical_field: canonicalField,
              source_columns: [answer],
              transformation:
                canonicalField === 'date'
                  ? 'date_parse'
                  : canonicalField === 'amount'
                    ? 'signed'
                    : 'identity',
              confidence: 1,
            },
          ]
        } else {
          nextMapping.answers = { ...nextMapping.answers, [question.id]: answer }
        }
      }
      const saved = await updateCsvImportMapping(session.id, {
        version: currentVersion,
        mapping: nextMapping,
      })
      const queued = await reanalyzeCsvImport(session.id, saved.version)
      setCurrentVersion(queued.version)
      onSessionChange?.(queued)
    } catch (error: unknown) {
      setRequestError(error instanceof Error ? error.message : 'Unable to apply these answers')
    } finally {
      setQuestionPending(false)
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
    setRequestError(null)
    try {
      const next =
        action === 'approve'
          ? await approveCsvImportProposalGroup(groupId, version)
          : await rejectCsvImportProposalGroup(groupId, version)
      replaceProposalGroup(next)
    } catch (error: unknown) {
      try {
        replaceProposalGroup(await getCsvImportProposalGroup(groupId))
      } catch {
        // Preserve the actionable error below when the refresh also fails.
      }
      setRequestError(
        error instanceof Error ? error.message : `Unable to ${action} this proposal group`
      )
    } finally {
      setProposalPendingGroupId(null)
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        className="max-h-[min(860px,calc(100vh-32px))] max-w-[min(1180px,calc(100vw-32px))] gap-0 overflow-hidden rounded-[22px] bg-background p-0"
        showClose={false}
        motion="none"
        onEscapeKeyDown={(event) => {
          if (closeBlocked) event.preventDefault()
        }}
        onPointerDownOutside={(event) => {
          if (closeBlocked) event.preventDefault()
        }}
        onInteractOutside={(event) => {
          if (closeBlocked) event.preventDefault()
        }}
      >
        <AnimatePresence initial={false} mode="wait">
          {surface === 'review' ? (
            <motion.div
              key="review"
              variants={surfaceVariants}
              initial="initial"
              animate="animate"
              exit="exit"
              className="flex max-h-[inherit] min-h-[620px] flex-col overflow-hidden"
            >
              <header className="flex shrink-0 items-start justify-between gap-4 border-b border-warm-200/80 px-5 py-4 sm:px-6">
                <div className="flex min-w-0 items-start gap-3">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-[11px] bg-warm-icon text-warm-700">
                    <HugeiconsIcon icon={File02Icon} size={16} strokeWidth={1.6} aria-hidden />
                  </span>
                  <div className="min-w-0">
                    <DialogTitle asChild>
                      <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-foreground">
                        Import workspace
                      </h2>
                    </DialogTitle>
                    <DialogDescription className="sr-only">
                      Inspect CSV mappings and decide which transactions to import into the ledger.
                    </DialogDescription>
                    <p className="mt-1 truncate text-[10px] text-warm-500">
                      {session.filename} · {session.counts.total.toLocaleString()} rows · version{' '}
                      {session.version}
                    </p>
                  </div>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Close import workspace"
                  onClick={() => handleOpenChange(false)}
                  className="rounded-full text-warm-500 hover:bg-warm-100 hover:text-foreground"
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={14} strokeWidth={1.8} aria-hidden />
                </Button>
              </header>

              <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[280px_minmax(0,1fr)]">
                <aside className="min-h-0 overflow-y-auto border-b border-warm-200/80 bg-warm-surface md:border-b-0 md:border-r">
                  <ClarificationPanel
                    questions={session.questions ?? []}
                    rawHeaders={rawHeaders}
                    answers={questionAnswers}
                    pending={questionPending}
                    onAnswerChange={(questionId, value) =>
                      setQuestionAnswers((current) => ({ ...current, [questionId]: value }))
                    }
                    onSubmit={handleQuestionSubmit}
                  />
                  <MappingSummary session={session} />
                  <MatchList
                    title="Account matches"
                    matches={accountMatches}
                    emptyLabel="Accounts will appear after entity resolution."
                  />
                  <MatchList
                    title="Category matches"
                    matches={categoryMatches}
                    emptyLabel="Categories will appear after entity resolution."
                  />
                </aside>

                <main className="flex min-h-0 min-w-0 flex-col bg-background">
                  <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-warm-100 px-4 py-3">
                    <div>
                      <h3 className="text-[11px] font-semibold text-foreground">
                        Transaction preview
                      </h3>
                      <p className="mt-0.5 text-[9px] text-warm-500">
                        {data?.total?.toLocaleString() ?? session.counts.total.toLocaleString()}{' '}
                        matching rows
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      <HugeiconsIcon
                        icon={FilterMailIcon}
                        size={12}
                        strokeWidth={1.7}
                        className="mr-0.5 text-warm-400"
                        aria-hidden
                      />
                      <FilterSelect
                        label="Decision filter"
                        value={decision}
                        onChange={(value) => {
                          setDecision(value as CsvImportRowDecision | 'all')
                          setPage(1)
                        }}
                      >
                        <option value="all">All decisions</option>
                        <option value="include">Included</option>
                        <option value="exclude">Excluded</option>
                      </FilterSelect>
                      <FilterSelect
                        label="Confidence filter"
                        value={confidence}
                        onChange={(value) => {
                          setConfidence(value as CsvImportConfidenceBand | 'all')
                          setPage(1)
                        }}
                      >
                        <option value="all">All confidence</option>
                        <option value="high">High confidence</option>
                        <option value="medium">Medium confidence</option>
                        <option value="low">Low confidence</option>
                      </FilterSelect>
                      {accountOptions.length > 0 ? (
                        <FilterSelect
                          label="Account filter"
                          value={accountId}
                          onChange={(value) => {
                            setAccountId(value)
                            setPage(1)
                          }}
                        >
                          <option value="">All accounts</option>
                          {accountOptions.map(([id, name]) => (
                            <option key={id} value={id}>
                              {name}
                            </option>
                          ))}
                        </FilterSelect>
                      ) : null}
                      {categoryOptions.length > 0 ? (
                        <VestrySearchableSelection
                          ariaLabel="Category filter"
                          value={categoryId}
                          onValueChange={(value) => { setCategoryId(value); setPage(1) }}
                          searchPlaceholder="Search categories"
                          options={[
                            { value: '', label: 'All categories' },
                            ...categoryOptions.map(([id, name]) => ({ value: id, label: name,
                              icon: <CategoryIconPreview iconKey={categoryData?.items.find((item) => item.id === id)?.icon_key} name={name} size={20} />,
                            })),
                          ]}
                          triggerClassName="h-8 w-auto text-xs"
                        />
                      ) : null}
                    </div>
                  </div>

                  {requestError ? (
                    <div
                      className="m-4 rounded-[12px] border border-red-edge bg-red-soft px-3 py-2 text-[10px] text-red-ink"
                      role="alert"
                    >
                      {requestError}
                    </div>
                  ) : null}

                  <div className="min-h-0 flex-1 overflow-auto">
                    {proposalGroups.length > 0 ? (
                      <section
                        className="space-y-3 border-b border-warm-100 bg-surface-soft px-4 py-4"
                        aria-labelledby="csv-recurring-proposals-title"
                      >
                        <div>
                          <h3
                            id="csv-recurring-proposals-title"
                            className="text-[11px] font-semibold text-foreground"
                          >
                            Recurring proposals
                          </h3>
                          <p className="mt-0.5 text-[9px] leading-4 text-warm-500">
                            Subscription and installment candidates use the same approval cards as
                            chat.
                          </p>
                        </div>
                        {proposalGroups.map((group) => (
                          <div
                            key={group.group_id}
                            className={cn(
                              proposalPendingGroupId === group.group_id &&
                                'pointer-events-none opacity-70'
                            )}
                          >
                            <ToolPermissionCard
                              proposalGroup={group}
                              messageId={0}
                              canAct={group.status === 'pending'}
                              compactTransactionTable
                              onApproveProposalGroup={(_messageId, groupId, version) =>
                                handleProposalGroupAction('approve', groupId, version)
                              }
                              onRejectProposalGroup={(_messageId, groupId, version) =>
                                handleProposalGroupAction('reject', groupId, version)
                              }
                            />
                          </div>
                        ))}
                      </section>
                    ) : null}
                    <RowsTable
                      data={data}
                      loading={loading}
                      pendingRowId={pendingRowId}
                      onDecisionChange={handleDecisionChange}
                    />
                  </div>

                  <div className="flex shrink-0 items-center justify-between gap-3 border-t border-warm-100 px-4 py-2.5">
                    <p className="text-[9px] tabular-nums text-warm-500">
                      Page {page} of {totalPages}
                      {data ? ` · ${data.total.toLocaleString()} rows` : ''}
                    </p>
                    <div className="flex items-center gap-1">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        aria-label="Previous page"
                        disabled={page <= 1 || loading}
                        onClick={() => setPage((current) => Math.max(1, current - 1))}
                      >
                        <HugeiconsIcon
                          icon={ArrowLeft01Icon}
                          size={12}
                          strokeWidth={1.8}
                          aria-hidden
                        />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        aria-label="Next page"
                        disabled={page >= totalPages || loading}
                        onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                      >
                        <HugeiconsIcon
                          icon={ArrowRight01Icon}
                          size={12}
                          strokeWidth={1.8}
                          aria-hidden
                        />
                      </Button>
                    </div>
                  </div>
                </main>
              </div>

              <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-warm-200/80 bg-surface-soft px-5 py-3 sm:px-6">
                <p className="text-[9px] leading-4 text-warm-500">
                  No ledger entries are posted until this import is approved.
                </p>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => handleOpenChange(false)}
                  >
                    Close
                  </Button>
                  {session.status === 'ready' ? (
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => {
                        setRequestError(null)
                        setWorkspaceStep('confirm')
                      }}
                      disabled={!canApprove || pendingRowId !== null}
                    >
                      <HugeiconsIcon
                        icon={ArrowRight01Icon}
                        size={13}
                        strokeWidth={1.8}
                        aria-hidden
                      />
                      Continue to confirm
                    </Button>
                  ) : null}
                </div>
              </footer>
            </motion.div>
          ) : surface === 'confirm' ? (
            <motion.div
              key="confirm"
              variants={surfaceVariants}
              initial="initial"
              animate="animate"
              exit="exit"
              className="flex max-h-[inherit] min-h-[620px] flex-col overflow-hidden"
            >
              <header className="flex shrink-0 items-start justify-between gap-4 border-b border-warm-200/80 px-5 py-4 sm:px-6">
                <div className="flex min-w-0 items-start gap-3">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-[11px] bg-warm-icon text-warm-700">
                    <HugeiconsIcon icon={File02Icon} size={16} strokeWidth={1.6} aria-hidden />
                  </span>
                  <div className="min-w-0">
                    <DialogTitle asChild>
                      <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-foreground">
                        Confirm import
                      </h2>
                    </DialogTitle>
                    <DialogDescription className="mt-1 truncate text-[10px] text-warm-500">
                      Review the final facts before anything is posted to the ledger.
                    </DialogDescription>
                  </div>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Close import workspace"
                  onClick={() => handleOpenChange(false)}
                  className="rounded-full text-warm-500 hover:bg-warm-100 hover:text-foreground"
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={14} strokeWidth={1.8} aria-hidden />
                </Button>
              </header>

              <main className="min-h-0 flex-1 overflow-y-auto bg-background px-5 py-6 sm:px-8 sm:py-8">
                <div className="mx-auto max-w-[720px]">
                  <div>
                    <p className="text-[10px] font-medium text-warm-500">Final approval</p>
                    <h3 className="mt-1 text-[20px] font-semibold tracking-[-0.025em] text-foreground">
                      Check this batch before importing
                    </h3>
                    <p className="mt-2 max-w-[600px] text-[11px] leading-5 text-warm-500">
                      Only rows marked Included will be posted. Excluded rows stay out; duplicate
                      and exception counts are review signals and may overlap.
                    </p>
                  </div>

                  <dl className="mt-6 border-y border-warm-200/80">
                    <div className="grid gap-1 border-b border-warm-200/70 px-4 py-3 sm:grid-cols-[150px_minmax(0,1fr)] sm:items-center">
                      <dt className="text-[10px] font-medium text-warm-500">File</dt>
                      <dd className="min-w-0 break-words text-[11px] font-medium text-foreground">
                        {session.filename}
                      </dd>
                    </div>
                    <div className="grid gap-1 border-b border-warm-200/70 px-4 py-3 sm:grid-cols-[150px_minmax(0,1fr)] sm:items-center">
                      <dt className="text-[10px] font-medium text-warm-500">Date range</dt>
                      <dd className="text-[11px] font-medium text-foreground">
                        {formatDateRange(session.date_range)}
                      </dd>
                    </div>
                    <div className="grid gap-1 px-4 py-3 sm:grid-cols-[150px_minmax(0,1fr)] sm:items-center">
                      <dt className="text-[10px] font-medium text-warm-500">Currencies</dt>
                      <dd className="text-[11px] font-medium text-foreground">
                        {session.currencies?.length
                          ? session.currencies.join(', ')
                          : 'Not detected'}
                      </dd>
                    </div>
                  </dl>

                  <section className="mt-6" aria-labelledby="confirm-decision-counts-title">
                    <h3
                      id="confirm-decision-counts-title"
                      className="text-[11px] font-semibold text-foreground"
                    >
                      Transaction decisions
                    </h3>
                    <dl className="mt-3 grid grid-cols-2 border-y border-warm-200/80 sm:grid-cols-4">
                      {(
                        [
                          ['Remaining', pendingTransactionCount(session)],
                          ['Excluded', session.counts.excluded],
                          ['Duplicates', session.counts.duplicates],
                          ['Exceptions', session.counts.exceptions],
                        ] as const
                      ).map(([label, count], index) => (
                        <div
                          key={label}
                          className={cn(
                            'px-3 py-3',
                            index === 0 && 'border-b border-r border-warm-200/80 sm:border-b-0',
                            index === 1 && 'border-b border-warm-200/80 sm:border-b-0 sm:border-l',
                            index === 2 && 'border-r border-warm-200/80 sm:border-r-0 sm:border-l',
                            index === 3 && 'sm:border-l sm:border-warm-200/80'
                          )}
                        >
                          <dt className="text-[9px] font-medium text-warm-500">{label}</dt>
                          <dd className="mt-1 text-[18px] font-semibold tabular-nums tracking-[-0.02em] text-foreground">
                            {count.toLocaleString()}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </section>

                  <section className="mt-6" aria-labelledby="confirm-target-accounts-title">
                    <h3
                      id="confirm-target-accounts-title"
                      className="text-[11px] font-semibold text-foreground"
                    >
                      Matched target accounts
                    </h3>
                    {matchedAccountNames.length > 0 ? (
                      <ul className="mt-3 flex flex-wrap gap-2">
                        {matchedAccountNames.map((accountName) => (
                          <li
                            key={accountName}
                            className="rounded-full border border-warm-200/80 bg-warm-surface px-3 py-1.5 text-[10px] font-medium text-strong"
                          >
                            {accountName}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-2 text-[10px] leading-4 text-warm-500">
                        No matched target accounts were returned for this import.
                      </p>
                    )}
                  </section>

                  <AnimatePresence initial={false}>
                    {requestError ? (
                      <motion.div
                        key="confirm-request-error"
                        initial={{ opacity: 0, y: shouldReduceMotion ? 0 : -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: shouldReduceMotion ? 0 : -4 }}
                        transition={{ duration: shouldReduceMotion ? 0.12 : 0.16 }}
                        className="mt-6 rounded-[12px] border border-red-edge bg-red-soft px-3 py-2 text-[10px] text-red-ink"
                        role="alert"
                      >
                        {requestError}
                      </motion.div>
                    ) : null}
                  </AnimatePresence>
                </div>
              </main>

              <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-warm-200/80 bg-surface-soft px-5 py-3 sm:px-6">
                <p className="text-[9px] leading-4 text-warm-500">
                  This is the final approval step.
                </p>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setRequestError(null)
                      setWorkspaceStep('review')
                    }}
                  >
                    <HugeiconsIcon icon={ArrowLeft01Icon} size={13} strokeWidth={1.8} aria-hidden />
                    Back to review
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    onClick={handleApprove}
                    disabled={!canApprove || approvePending || approvalSubmitted}
                  >
                    <HugeiconsIcon
                      icon={CheckmarkCircle02Icon}
                      size={13}
                      strokeWidth={1.8}
                      aria-hidden
                    />
                    Import {transactionLabel(pendingTransactionCount(session))}
                  </Button>
                </div>
              </footer>
            </motion.div>
          ) : surface === 'committing' ? (
            <motion.div
              key="committing"
              variants={surfaceVariants}
              initial="initial"
              animate="animate"
              exit="exit"
              className="flex max-h-[inherit] min-h-[620px] flex-col overflow-hidden"
            >
              <header className="flex shrink-0 items-start gap-3 border-b border-warm-200/80 px-5 py-4 sm:px-6">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-[11px] bg-warm-icon text-warm-700">
                  <HugeiconsIcon icon={Database01Icon} size={16} strokeWidth={1.6} aria-hidden />
                </span>
                <div className="min-w-0">
                  <DialogTitle asChild>
                    <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-foreground">
                      Importing transactions
                    </h2>
                  </DialogTitle>
                  <DialogDescription className="mt-1 truncate text-[10px] text-warm-500">
                    {session.filename}
                  </DialogDescription>
                </div>
              </header>

              <output
                className="flex min-h-0 flex-1 items-center justify-center bg-background px-6 py-12"
                aria-live="polite"
                aria-atomic="true"
              >
                <div className="mx-auto max-w-[480px] text-center">
                  <div className="mx-auto flex size-16 items-center justify-center rounded-[20px] border border-warm-200/80 bg-warm-surface text-warm-700 shadow-[0_8px_24px_rgba(28,25,23,calc(0.06*var(--shadow-strength)))]">
                    <HugeiconsIcon icon={Database01Icon} size={26} strokeWidth={1.5} aria-hidden />
                  </div>
                  <h3 className="mt-6 text-[22px] font-semibold tracking-[-0.03em] text-foreground">
                    Posting approved transactions
                  </h3>
                  <p className="mx-auto mt-3 max-w-[420px] text-[11px] leading-5 text-warm-500">
                    Vestry is committing this approved batch to the ledger as one durable operation.
                    The receipt will appear when the ledger returns a final result.
                  </p>
                  <div className="mx-auto mt-6 max-w-[360px] rounded-[14px] border border-warm-200/80 bg-surface-soft px-4 py-3 text-left">
                    <p className="text-[9px] font-medium text-warm-500">Current operation</p>
                    <p className="mt-1 break-words text-[11px] font-medium text-foreground">
                      {session.filename}
                    </p>
                    <p className="mt-2 text-[9px] leading-4 text-warm-500">
                      Closing is disabled until the ledger returns a final state.
                    </p>
                  </div>
                </div>
              </output>
            </motion.div>
          ) : (
            <motion.div
              key="committed"
              variants={surfaceVariants}
              initial="initial"
              animate="animate"
              exit="exit"
              className="flex max-h-[inherit] min-h-[620px] flex-col overflow-hidden"
            >
              <header className="flex shrink-0 items-start gap-3 border-b border-warm-200/80 px-5 py-4 sm:px-6">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-[11px] bg-import-success-surface text-emerald-ink">
                  <HugeiconsIcon
                    icon={CheckmarkCircle02Icon}
                    size={16}
                    strokeWidth={1.7}
                    aria-hidden
                  />
                </span>
                <div className="min-w-0">
                  <DialogTitle asChild>
                    <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-foreground">
                      Import receipt
                    </h2>
                  </DialogTitle>
                  <DialogDescription className="mt-1 truncate text-[10px] text-warm-500">
                    {session.filename}
                  </DialogDescription>
                </div>
              </header>

              <output
                className="min-h-0 flex-1 overflow-y-auto bg-background px-5 py-8 sm:px-8 sm:py-10"
                aria-live="polite"
                aria-atomic="true"
              >
                <div className="mx-auto max-w-[680px] text-center">
                  <motion.div
                    initial={{ opacity: 0, scale: shouldReduceMotion ? 1 : 0.96 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{
                      duration: shouldReduceMotion ? 0.12 : 0.24,
                      ease: [0.2, 0, 0, 1],
                    }}
                    className="mx-auto flex size-16 items-center justify-center rounded-full bg-import-success-surface text-emerald-ink"
                  >
                    <HugeiconsIcon
                      icon={CheckmarkCircle02Icon}
                      size={30}
                      strokeWidth={1.6}
                      aria-hidden
                    />
                  </motion.div>

                  <motion.div
                    initial="hidden"
                    animate="visible"
                    variants={{
                      hidden: {},
                      visible: {
                        transition: { staggerChildren: shouldReduceMotion ? 0 : 0.04 },
                      },
                    }}
                  >
                    <motion.div
                      variants={{
                        hidden: { opacity: 0, y: shouldReduceMotion ? 0 : 4 },
                        visible: {
                          opacity: 1,
                          y: 0,
                          transition: { duration: shouldReduceMotion ? 0.12 : 0.18 },
                        },
                      }}
                    >
                      <h3 className="mt-6 text-[24px] font-semibold tracking-[-0.035em] text-foreground">
                        {session.counts.committed !== null && session.counts.committed !== undefined
                          ? `${transactionLabel(session.counts.committed)} imported`
                          : 'Import complete'}
                      </h3>
                      <p className="mt-2 break-words text-[11px] text-warm-500">
                        {session.filename}
                      </p>
                    </motion.div>

                    <motion.dl
                      variants={{
                        hidden: { opacity: 0, y: shouldReduceMotion ? 0 : 4 },
                        visible: {
                          opacity: 1,
                          y: 0,
                          transition: { duration: shouldReduceMotion ? 0.12 : 0.18 },
                        },
                      }}
                      className="mx-auto mt-6 grid max-w-[420px] grid-cols-2 gap-2 text-left"
                    >
                      <div className="rounded-[14px] border border-warm-200/80 bg-surface-soft px-4 py-3">
                        <dt className="text-[9px] font-medium text-warm-500">Excluded</dt>
                        <dd className="mt-1 text-[18px] font-semibold tabular-nums tracking-[-0.02em] text-foreground">
                          {session.counts.excluded.toLocaleString()}
                        </dd>
                      </div>
                      <div className="rounded-[14px] border border-warm-200/80 bg-surface-soft px-4 py-3">
                        <dt className="text-[9px] font-medium text-warm-500">Duplicates</dt>
                        <dd className="mt-1 text-[18px] font-semibold tabular-nums tracking-[-0.02em] text-foreground">
                          {session.counts.duplicates.toLocaleString()}
                        </dd>
                      </div>
                    </motion.dl>

                    {proposalCount > 0 || (session.proposal_warnings?.length ?? 0) > 0 ? (
                      <motion.section
                        variants={{
                          hidden: { opacity: 0, y: shouldReduceMotion ? 0 : 4 },
                          visible: {
                            opacity: 1,
                            y: 0,
                            transition: { duration: shouldReduceMotion ? 0.12 : 0.18 },
                          },
                        }}
                        className="mx-auto mt-4 max-w-[520px] rounded-[14px] border border-amber-edge/70 bg-amber-soft/70 px-4 py-3 text-left"
                        aria-labelledby="import-follow-up-title"
                      >
                        <h4
                          id="import-follow-up-title"
                          className="text-[10px] font-semibold text-amber-ink"
                        >
                          Follow-up review
                        </h4>
                        {proposalCount > 0 ? (
                          <p className="mt-1 text-[10px] leading-4 text-amber-ink/80">
                            {proposalCount.toLocaleString()} recurring{' '}
                            {proposalCount === 1 ? 'proposal needs' : 'proposals need'} separate
                            review.
                          </p>
                        ) : null}
                        {session.proposal_warnings?.length ? (
                          <ul className="mt-2 list-disc space-y-1 pl-4 text-[10px] leading-4 text-amber-ink/80">
                            {session.proposal_warnings.map((warning) => (
                              <li key={warning}>{warning}</li>
                            ))}
                          </ul>
                        ) : null}
                      </motion.section>
                    ) : null}

                    {session.reconciliation_accounts?.length ? (
                      <motion.section
                        variants={{
                          hidden: { opacity: 0, y: shouldReduceMotion ? 0 : 4 },
                          visible: {
                            opacity: 1,
                            y: 0,
                            transition: { duration: shouldReduceMotion ? 0.12 : 0.18 },
                          },
                        }}
                        className="mx-auto mt-4 max-w-[520px] rounded-[14px] border border-warm-200/80 bg-surface-soft px-4 py-3 text-left"
                        aria-labelledby="import-reconciliation-title"
                      >
                        <h4
                          id="import-reconciliation-title"
                          className="text-[10px] font-semibold text-foreground"
                        >
                          Reconcile opening balances
                        </h4>
                        <div className="mt-2 flex flex-wrap gap-2">
                          {session.reconciliation_accounts.map((account) => (
                            <Button key={account.account_id} asChild variant="outline" size="xs">
                              <a href={`/accounts/${encodeURIComponent(account.account_id)}`}>
                                Reconcile {account.name}
                              </a>
                            </Button>
                          ))}
                        </div>
                      </motion.section>
                    ) : null}
                  </motion.div>
                </div>
              </output>

              <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-warm-200/80 bg-surface-soft px-5 py-3 sm:px-6">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => handleOpenChange(false)}
                >
                  Close
                </Button>
                <Button asChild size="sm">
                  <a href="/transactions">
                    View transactions
                    <HugeiconsIcon
                      icon={ArrowRight01Icon}
                      size={13}
                      strokeWidth={1.8}
                      aria-hidden
                    />
                  </a>
                </Button>
              </footer>
            </motion.div>
          )}
        </AnimatePresence>
      </DialogContent>
    </Dialog>
  )
}
