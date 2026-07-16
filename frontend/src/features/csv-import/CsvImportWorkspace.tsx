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
  ArrowLeft01Icon,
  ArrowRight01Icon,
  Cancel01Icon,
  CancelCircleIcon,
  CheckmarkCircle02Icon,
  Database01Icon,
  File02Icon,
  FilterIcon,
  RefreshIcon,
  SourceCodeIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ReactNode, useEffect, useState } from 'react'
import {
  approveCsvImport,
  approveCsvImportProposalGroup,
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
  debit: 'Debit',
  credit: 'Credit',
  currency: 'Currency',
  account: 'Account',
  category: 'Category',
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

function formatAmount(amount?: number | null, currency?: string | null): string {
  if (amount === null || amount === undefined) return '—'
  try {
    return new Intl.NumberFormat('en-HK', {
      style: currency ? 'currency' : 'decimal',
      currency: currency || undefined,
      currencyDisplay: 'narrowSymbol',
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(amount)
  } catch {
    return `${currency ? `${currency} ` : ''}${amount.toFixed(2)}`
  }
}

function createApprovalKey(sessionId: string, version: number): string {
  const entropy =
    typeof globalThis.crypto?.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `csv-import-${sessionId}-${version}-${entropy}`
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
    <section className="border-t border-stone-200/80 px-5 py-4" aria-label={title}>
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-[11px] font-semibold tracking-[-0.01em] text-zinc-900">{title}</h3>
        <span className="text-[10px] tabular-nums text-stone-400">{matches.length}</span>
      </div>

      {matches.length === 0 ? (
        <p className="mt-2 text-[10px] leading-4 text-stone-500">{emptyLabel}</p>
      ) : (
        <ul className="mt-2.5 space-y-1.5">
          {matches.slice(0, 4).map((match) => (
            <li
              key={`${match.source_value}:${match.entity_id || matchDestination(match)}`}
              className="rounded-[10px] border border-stone-200/70 bg-white px-2.5 py-2"
            >
              <div className="flex items-center gap-1.5 text-[10px] leading-4">
                <span className="min-w-0 flex-1 truncate text-stone-500" title={match.source_value}>
                  {match.source_value}
                </span>
                <HugeiconsIcon
                  icon={ArrowRight01Icon}
                  size={10}
                  strokeWidth={1.7}
                  className="shrink-0 text-stone-300"
                  aria-hidden
                />
                <span
                  className="min-w-0 flex-1 truncate font-medium text-zinc-800"
                  title={matchDestination(match)}
                >
                  {matchDestination(match)}
                </span>
              </div>
              {match.confidence !== null && match.confidence !== undefined ? (
                <p className="mt-1 text-[9px] tabular-nums text-stone-400">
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
          className="text-stone-500"
          aria-hidden
        />
        <h3
          id="mapping-summary-title"
          className="text-[11px] font-semibold tracking-[-0.01em] text-zinc-900"
        >
          Column mapping
        </h3>
      </div>

      {fields.length === 0 ? (
        <p className="mt-2.5 text-[10px] leading-4 text-stone-500">
          Mapping will appear after column analysis.
        </p>
      ) : (
        <dl className="mt-3 space-y-2">
          {fields.map((field) => (
            <div
              key={`${field.canonical_field}:${field.source_columns.join('|')}`}
              className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,0.75fr)] items-center gap-1.5 text-[10px]"
            >
              <dt className="truncate text-stone-500" title={field.source_columns.join(' + ')}>
                {field.source_columns.join(' + ')}
              </dt>
              <HugeiconsIcon
                icon={ArrowRight01Icon}
                size={10}
                strokeWidth={1.7}
                className="text-stone-300"
                aria-hidden
              />
              <dd className="truncate font-medium text-zinc-800">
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
    'transaction_id',
    'balance',
  ])
  const actionable = questions.filter(
    (question) => (question.options?.length ?? 0) > 0 || mappableFields.has(question.id)
  )

  return (
    <section className="border-b border-stone-200/80 bg-amber-50/45 px-5 py-4">
      <div className="flex items-start gap-2.5">
        <HugeiconsIcon
          icon={Database01Icon}
          size={13}
          strokeWidth={1.7}
          className="mt-0.5 shrink-0 text-amber-700"
          aria-hidden
        />
        <div className="min-w-0 flex-1">
          <h3 className="text-[11px] font-semibold text-zinc-900">Vestry needs your input</h3>
          <p className="mt-1 text-[10px] leading-4 text-stone-600">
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
                className="block text-[10px] leading-4 text-zinc-700"
              >
                {question.prompt}
              </label>
              {options.length > 0 ? (
                <select
                  id={`csv-question-${question.id}`}
                  value={answers[question.id] ?? ''}
                  onChange={(event) => onAnswerChange(question.id, event.target.value)}
                  className="mt-1.5 h-8 w-full rounded-[9px] border border-stone-200 bg-white px-2 text-[10px] text-zinc-800 outline-none focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200"
                >
                  <option value="">Choose an answer</option>
                  {options.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              ) : (
                <p className="mt-1 text-[9px] leading-4 text-stone-500">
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
          {pending ? 'Reanalyzing…' : 'Apply answers and reanalyze'}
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
    <span className="inline-flex items-center gap-1.5 text-[9px] tabular-nums text-stone-400">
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
      className="h-7 max-w-36 rounded-[9px] border border-stone-200 bg-white px-2 text-[10px] text-zinc-700 outline-none transition-colors hover:border-stone-300 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200"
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
            className="h-14 animate-pulse rounded-[10px] bg-stone-100"
            style={{ animationDelay: `${skeleton.delay}ms` }}
          />
        ))}
      </div>
    )
  }

  if (!data || data.items.length === 0) {
    return (
      <div className="flex min-h-72 flex-col items-center justify-center px-6 text-center">
        <span className="flex size-10 items-center justify-center rounded-full border border-stone-200 bg-stone-50 text-stone-500">
          <HugeiconsIcon icon={Database01Icon} size={16} strokeWidth={1.7} aria-hidden />
        </span>
        <p className="mt-3 text-[12px] font-medium text-zinc-800">No matching rows</p>
        <p className="mt-1 text-[10px] leading-4 text-stone-500">
          Change the filters or wait for analysis to finish.
        </p>
      </div>
    )
  }

  return (
    <Table className="min-w-[850px] table-fixed">
      <TableHeader className="sticky top-0 z-10 bg-[#fbfaf8]">
        <TableRow className="hover:bg-transparent">
          <TableHead className="h-9 w-14 px-3 text-[9px] font-medium text-stone-500">Row</TableHead>
          <TableHead className="h-9 w-28 px-3 text-[9px] font-medium text-stone-500">
            Date
          </TableHead>
          <TableHead className="h-9 px-3 text-[9px] font-medium text-stone-500">
            Description
          </TableHead>
          <TableHead className="h-9 w-36 px-3 text-[9px] font-medium text-stone-500">
            Account
          </TableHead>
          <TableHead className="h-9 w-36 px-3 text-[9px] font-medium text-stone-500">
            Category
          </TableHead>
          <TableHead className="h-9 w-28 px-3 text-right text-[9px] font-medium text-stone-500">
            Amount
          </TableHead>
          <TableHead className="h-9 w-12 px-2 text-right text-[9px] font-medium text-stone-500">
            <span className="sr-only">Decision</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.items.map((row) => (
          <TableRow
            key={row.id}
            className={cn(
              'h-14 border-stone-100 hover:bg-stone-50/80',
              row.decision === 'exclude' && 'bg-stone-50/60 opacity-60'
            )}
            style={{ contentVisibility: 'auto', containIntrinsicSize: '56px' }}
          >
            <TableCell className="px-3 py-2 text-[10px] tabular-nums text-stone-400">
              {row.row_number}
            </TableCell>
            <TableCell className="px-3 py-2 text-[10px] tabular-nums text-zinc-700">
              {formatRowDate(row.date)}
            </TableCell>
            <TableCell className="px-3 py-2">
              <p className="truncate text-[11px] font-medium text-zinc-900">
                {row.description || 'Untitled transaction'}
              </p>
              <div className="mt-1 flex items-center gap-2">
                <RowConfidence row={row} />
                {row.duplicate_status !== 'none' ? (
                  <span className="rounded-full bg-amber-50 px-1.5 py-0.5 text-[9px] text-amber-800">
                    {row.duplicate_status === 'exact' ? 'Exact duplicate' : 'Possible duplicate'}
                  </span>
                ) : null}
                {row.semantic ? (
                  <span
                    title={row.semantic.reason}
                    className={cn(
                      'rounded-full px-1.5 py-0.5 text-[9px]',
                      row.semantic.status === 'auto_resolved'
                        ? 'bg-blue-50 text-blue-700'
                        : 'bg-amber-50 text-amber-800'
                    )}
                  >
                    AI · {row.semantic.classification.replaceAll('_', ' ')}
                  </span>
                ) : null}
                {row.issues.length > 0 ? (
                  <span className="truncate text-[9px] text-red-600">{row.issues[0]}</span>
                ) : null}
              </div>
            </TableCell>
            <TableCell className="truncate px-3 py-2 text-[10px] text-zinc-700">
              {row.account?.name || 'Unresolved'}
            </TableCell>
            <TableCell className="truncate px-3 py-2 text-[10px] text-zinc-700">
              {row.category?.name || 'Uncategorized'}
            </TableCell>
            <TableCell className="px-3 py-2 text-right text-[11px] font-medium tabular-nums text-zinc-900">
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
                  'text-stone-400',
                  row.decision === 'include'
                    ? 'hover:bg-red-50 hover:text-red-600'
                    : 'hover:bg-emerald-50 hover:text-emerald-700'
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

  useEffect(() => {
    setPage(1)
    setDecision('all')
    setConfidence('all')
    setAccountId('')
    setCategoryId('')
  }, [session.id])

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
  }, [session.version])

  useEffect(() => {
    setApprovalSubmitted(session.status !== 'ready')
  }, [session.id, session.status])

  useEffect(() => {
    if (!open) return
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
  }, [accountId, categoryId, confidence, decision, open, page, pageSize, session.id])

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
  const canApprove =
    session.status === 'ready' &&
    session.counts.included > 0 &&
    (!session.allowed_actions || session.allowed_actions.includes('approve'))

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
    if (!canApprove || approvePending || approvalSubmitted) return
    setApprovePending(true)
    setRequestError(null)
    try {
      const updatedSession = await approveCsvImport(session.id, {
        version: currentVersion,
        idempotency_key: createApprovalKey(session.id, currentVersion),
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
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-h-[min(860px,calc(100vh-32px))] max-w-[min(1180px,calc(100vw-32px))] gap-0 overflow-hidden rounded-[22px] bg-white p-0"
        showClose={false}
        motion="none"
      >
        <div className="flex max-h-[inherit] min-h-[620px] flex-col overflow-hidden">
          <header className="flex shrink-0 items-start justify-between gap-4 border-b border-stone-200/80 px-5 py-4 sm:px-6">
            <div className="flex min-w-0 items-start gap-3">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-[11px] bg-[#f2efe9] text-stone-700">
                <HugeiconsIcon icon={File02Icon} size={16} strokeWidth={1.6} aria-hidden />
              </span>
              <div className="min-w-0">
                <DialogTitle asChild>
                  <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-zinc-950">
                    Import workspace
                  </h2>
                </DialogTitle>
                <DialogDescription className="sr-only">
                  Inspect CSV mappings and decide which transactions to import into the ledger.
                </DialogDescription>
                <p className="mt-1 truncate text-[10px] text-stone-500">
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
              onClick={() => onOpenChange(false)}
              className="text-stone-500 hover:bg-stone-100 hover:text-zinc-900"
            >
              <HugeiconsIcon icon={Cancel01Icon} size={14} strokeWidth={1.8} aria-hidden />
            </Button>
          </header>

          <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[280px_minmax(0,1fr)]">
            <aside className="min-h-0 overflow-y-auto border-b border-stone-200/80 bg-[#f7f5f1] md:border-b-0 md:border-r">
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

            <main className="flex min-h-0 min-w-0 flex-col bg-white">
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-stone-100 px-4 py-3">
                <div>
                  <h3 className="text-[11px] font-semibold text-zinc-900">Transaction preview</h3>
                  <p className="mt-0.5 text-[9px] text-stone-500">
                    {data?.total?.toLocaleString() ?? session.counts.total.toLocaleString()}{' '}
                    matching rows
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-end gap-1.5">
                  <HugeiconsIcon
                    icon={FilterIcon}
                    size={12}
                    strokeWidth={1.7}
                    className="mr-0.5 text-stone-400"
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
                    <option value="pending">Pending</option>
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
                    <FilterSelect
                      label="Category filter"
                      value={categoryId}
                      onChange={(value) => {
                        setCategoryId(value)
                        setPage(1)
                      }}
                    >
                      <option value="">All categories</option>
                      {categoryOptions.map(([id, name]) => (
                        <option key={id} value={id}>
                          {name}
                        </option>
                      ))}
                    </FilterSelect>
                  ) : null}
                </div>
              </div>

              {requestError ? (
                <div
                  className="m-4 rounded-[12px] border border-red-100 bg-red-50 px-3 py-2 text-[10px] text-red-700"
                  role="alert"
                >
                  {requestError}
                </div>
              ) : null}

              <div className="min-h-0 flex-1 overflow-auto">
                {proposalGroups.length > 0 ? (
                  <section
                    className="space-y-3 border-b border-stone-100 bg-[#fbfaf8] px-4 py-4"
                    aria-labelledby="csv-recurring-proposals-title"
                  >
                    <div>
                      <h3
                        id="csv-recurring-proposals-title"
                        className="text-[11px] font-semibold text-zinc-900"
                      >
                        Recurring proposals
                      </h3>
                      <p className="mt-0.5 text-[9px] leading-4 text-stone-500">
                        Subscription and installment candidates use the same approval cards as chat.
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

              <div className="flex shrink-0 items-center justify-between gap-3 border-t border-stone-100 px-4 py-2.5">
                <p className="text-[9px] tabular-nums text-stone-500">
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
                    <HugeiconsIcon icon={ArrowLeft01Icon} size={12} strokeWidth={1.8} aria-hidden />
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

          <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-stone-200/80 bg-[#fbfaf8] px-5 py-3 sm:px-6">
            <p className="text-[9px] leading-4 text-stone-500">
              No ledger entries are posted until this import is approved.
            </p>
            <div className="flex items-center gap-1.5">
              <Button type="button" variant="outline" size="sm" onClick={() => onOpenChange(false)}>
                Close
              </Button>
              {canApprove ? (
                <Button
                  type="button"
                  size="sm"
                  onClick={handleApprove}
                  disabled={approvePending || approvalSubmitted || pendingRowId !== null}
                >
                  <HugeiconsIcon
                    icon={approvePending ? RefreshIcon : CheckmarkCircle02Icon}
                    size={13}
                    strokeWidth={1.8}
                    className={approvePending ? 'animate-spin' : undefined}
                    aria-hidden
                  />
                  {approvePending
                    ? 'Approving…'
                    : `Approve ${session.counts.included.toLocaleString()} ${
                        session.counts.included === 1 ? 'transaction' : 'transactions'
                      }`}
                </Button>
              ) : null}
            </div>
          </footer>
        </div>
      </DialogContent>
    </Dialog>
  )
}
