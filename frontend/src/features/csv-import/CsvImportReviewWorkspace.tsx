import { AccountAssignmentPicker } from '@/components/accounts/AccountAssignmentPicker'
import { AccountCardPill, formatMaskedCardLast4 } from '@/components/accounts/AccountCardPill'
import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import {
  CategoryTreeChildConnector,
  CategoryTreeMarker,
} from '@/components/common/CategoryTreeBranch'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import {
  ArrowDown01Icon,
  ArrowLeftRightIcon,
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import {
  AddValuePill,
  CategoryPathPreview,
  DashedAddPill,
  DetailPropertyRow,
  MetaFilledPill,
  TransactionReviewDetailEmpty,
  TransactionReviewDetailShell,
  metaPillClassName,
} from '@/components/transactions/review-detail'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { useCategories } from '@/features/categories/hooks'
import type { CategoryRecord } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { ApiError } from '@/shared/api'
import {
  getListAccountsAccountsGetQueryKey,
  useListAccountsAccountsGet,
} from '@/shared/api/generated/endpoints/accounts/accounts'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Alert02Icon,
  AlertCircleIcon,
  ArrowDownLeft01Icon,
  ArrowUpRight01Icon,
  Calendar03Icon,
  Cancel01Icon,
  Cash01Icon,
  CheckmarkCircle02Icon,
  CircleIcon,
  GitPullRequestClosedIcon,
  GitPullRequestCreateArrow,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  MinusSignIcon,
  RepeatIcon,
  Tag01Icon,
  Tick02Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { motion, useReducedMotion } from 'framer-motion'
import {
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { CsvImportAccountsConfirm } from './CsvImportAccountsConfirm'
import { CsvImportCategoriesConfirm } from './CsvImportCategoriesConfirm'
import { CsvImportJourney } from './CsvImportJourney'
import { CsvImportReviewBulkBar } from './CsvImportReviewBulkBar'
import { CsvImportReviewQueue } from './CsvImportReviewQueue'
import { RowStatusRing } from './RowStatusRing'
import {
  acceptCsvReviewResolution,
  acceptCsvReviewResolutionRows,
  approveCsvImport,
  approveCsvImportProposalGroup,
  assignCsvImportRows,
  confirmCsvImportAccounts,
  confirmCsvImportCategories,
  csvImportLedgerAccountsFromResponse,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRow,
  getCsvImportRows,
  getCsvReviewResolution,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  rejectCsvReviewResolutionItem,
  retryCsvImport,
  startCsvReviewResolution,
  updateCsvImportDuplicateDecisions,
  updateCsvImportMapping,
  updateCsvImportRow,
  updateCsvImportRowCurrency,
  updateCsvImportRowDecisions,
  updateCsvImportRowSettlement,
} from './api'
import { subcategoryRefineOptions } from './categoryRefine'
import { rowReadiness } from './rowReadiness'
import type {
  CsvImportAccountConfirmation,
  CsvImportAssignmentField,
  CsvImportAssignmentOption,
  CsvImportCanonicalField,
  CsvImportCategoryTreeNode,
  CsvImportDuplicateDecision,
  CsvImportEntityMatch,
  CsvImportLedgerAccount,
  CsvImportMapping,
  CsvImportQuestion,
  CsvImportResolutionFilter,
  CsvImportRow,
  CsvImportRowReadinessBlocker,
  CsvImportRowTransactionType,
  CsvImportRowsResponse,
  CsvImportSession,
  CsvReviewResolutionRun,
} from './types'

const DEFAULT_PAGE_SIZE = 500
const MAX_AI_RESOLUTION_ROWS = 500
const CURRENCY_CODES = currencyCodes as string[]
const POLLING_STATUSES = new Set(['queued', 'parsing', 'analyzing', 'committing'])
const REVIEW_STATUSES = new Set(['needs_input', 'ready'])

function csvImportConflictVersion(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null
  if (!error.body || typeof error.body !== 'object' || !('detail' in error.body)) return null
  const detail = (error.body as { detail?: unknown }).detail
  if (!detail || typeof detail !== 'object' || !('current_version' in detail)) return null
  const version = (detail as { current_version?: unknown }).current_version
  return typeof version === 'number' && Number.isInteger(version) ? version : null
}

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
  setupOpen?: boolean
  onSetupOpenChange?: (open: boolean) => void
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
  const iso = value.slice(0, 10)
  const date = new Date(`${iso}T00:00:00Z`)
  if (Number.isNaN(date.getTime())) return value
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso
  const year = date.getUTCFullYear()
  const month = String(date.getUTCMonth() + 1).padStart(2, '0')
  const day = String(date.getUTCDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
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

interface LedgerAccountsState {
  accounts: CsvImportLedgerAccount[] | null
  metaFor: (
    entity: CsvImportRow['account'] | CsvImportRow['counter_account']
  ) => CsvImportLedgerAccount | null
  metaForName: (name: string | null | undefined) => CsvImportLedgerAccount | null
}

/** Ledger accounts (card meta + balances) shared by queue pills and row pickers. */
function useLedgerAccounts(): LedgerAccountsState {
  const { data: accounts = null } = useListAccountsAccountsGet(undefined, {
    query: {
      select: csvImportLedgerAccountsFromResponse,
      staleTime: 5 * 60_000,
    },
  })
  const byKey = useMemo(() => {
    if (!accounts) return null
    const next = new Map<string, CsvImportLedgerAccount>()
    for (const item of accounts) next.set(`name:${item.name}`, item)
    for (const item of accounts) next.set(`id:${item.id}`, item)
    return next
  }, [accounts])
  const metaFor = useCallback(
    (entity: CsvImportRow['account'] | CsvImportRow['counter_account']) => {
      if (!entity || !byKey) return null
      return (
        (entity.id ? byKey.get(`id:${entity.id}`) : undefined) ??
        byKey.get(`name:${entity.name}`) ??
        null
      )
    },
    [byKey]
  )
  const metaForName = useCallback(
    (name: string | null | undefined) => {
      const trimmed = name?.trim()
      if (!trimmed || !byKey) return null
      return byKey.get(`name:${trimmed}`) ?? null
    },
    [byKey]
  )
  return { accounts, metaFor, metaForName }
}

function rowTitle(row: CsvImportRow): string {
  return row.description?.trim() || `Row ${row.row_number}`
}

interface RowReason {
  key: string
  code: string
  field: string | null
  message: string
}

/** Alert badge anchored to a property control when that field has a review issue. */
function FieldIssueIcon({ message }: { message: string; blocker?: boolean }) {
  const reduceMotion = Boolean(useReducedMotion())
  return (
    <motion.span
      initial={reduceMotion ? false : { opacity: 0, scale: 0.85 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 0.16, ease: [0.23, 1, 0.32, 1] }}
      className="ml-auto shrink-0"
      role="img"
      aria-label={message}
    >
      <HugeiconsIcon
        icon={AlertCircleIcon}
        size={14}
        strokeWidth={1.7}
        className="text-amber-500"
        aria-hidden
      />
    </motion.span>
  )
}

interface FieldFlag {
  message: string
  blocker: boolean
}

/** Which property control each server readiness-blocker code anchors to. */
const BLOCKER_FIELDS: Record<string, string> = {
  missing_date: 'date',
  missing_amount: 'amount',
  missing_currency: 'currency',
  unresolved_account: 'account',
  invalid_transaction_type: 'direction',
  unresolved_destination_account: 'counter_account',
  same_transfer_account: 'counter_account',
  missing_category: 'category',
  fx_settlement: 'settlement',
}

/** Backend issue fields that anchor to a differently-named property control. */
const ISSUE_FIELD_ALIASES: Record<string, string> = {
  settled_amount: 'settlement',
  settled_currency: 'settlement',
}

/** One flag per field: severity from readiness blockers, wording from the issue when present. */
function fieldFlag(
  reasons: RowReason[],
  blockers: CsvImportRowReadinessBlocker[],
  field: string,
  fallback?: { message: string } | null
): FieldFlag | undefined {
  const blocker = blockers.find((item) => BLOCKER_FIELDS[item.code] === field)
  const reason = reasons.find(
    (item) => item.field !== null && (ISSUE_FIELD_ALIASES[item.field] ?? item.field) === field
  )
  if (blocker || reason) {
    return {
      message: reason?.message ?? `Include needs ${blocker?.label}.`,
      blocker: Boolean(blocker),
    }
  }
  return fallback ? { message: fallback.message, blocker: false } : undefined
}

/** Optimistic local patch: drop field-anchored issues until silent refetch lands. */
function withoutFieldIssues(row: CsvImportRow, field: string): CsvImportRow {
  const details = row.issue_details ?? []
  const fieldMatches = (issueField: string | null | undefined) =>
    (ISSUE_FIELD_ALIASES[issueField ?? ''] ?? issueField) === field
  const removedMessages = new Set(
    details.filter((issue) => fieldMatches(issue.field)).map((issue) => issue.message)
  )
  const blockerCodes = new Set(
    Object.entries(BLOCKER_FIELDS)
      .filter(([, blockerField]) => blockerField === field)
      .map(([code]) => code)
  )
  const nextDetails =
    removedMessages.size === 0 ? details : details.filter((issue) => !fieldMatches(issue.field))
  const nextIssues =
    removedMessages.size === 0
      ? row.issues
      : row.issues.filter((message) => !removedMessages.has(message))
  const readiness = row.readiness
    ? {
        ...row.readiness,
        blockers: row.readiness.blockers.filter((blocker) => !blockerCodes.has(blocker.code)),
        checklist: row.readiness.checklist.map((item) => {
          if (item.id === field) return { ...item, done: true }
          // Settlement issues gate the FX checklist item, not a "settlement" id.
          if (field === 'settlement' && item.id === 'fx') return { ...item, done: true }
          return item
        }),
      }
    : row.readiness
  if (nextDetails === details && nextIssues === row.issues && readiness === row.readiness) {
    return row
  }
  return {
    ...row,
    issue_details: nextDetails,
    issues: nextIssues,
    readiness,
  }
}

/** Structured review reasons: code drives behaviour, field anchors controls.
 *  Review renders only backend ``issue_details`` — never checklist fallbacks.
 */
function rowReasons(row: CsvImportRow): RowReason[] {
  const details =
    row.issue_details ??
    row.issues.map((issue) => ({ code: 'unknown', message: issue, field: null }))
  const reasons: RowReason[] = details.map((issue, index) => ({
    key: `${issue.code}:${issue.field ?? ''}:${index}`,
    code: issue.code,
    field: issue.field ?? null,
    message: issue.message,
  }))
  if (reasons.length === 0 && row.duplicate_status !== 'none') {
    reasons.push({
      key: 'duplicate',
      code: 'possible_duplicate',
      field: 'duplicate',
      message:
        row.duplicate_status === 'exact'
          ? 'This row matches an existing transaction.'
          : 'This row may match an existing transaction.',
    })
  }
  return reasons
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

function isCrossCurrencySettlementFailure(error?: string | null): boolean {
  return /cross-currency transfer.*actual received amount/i.test(error ?? '')
}

function isTechnicalImportFailure(error?: string | null): boolean {
  return /(?:Traceback|__init__|unexpected keyword argument|TransactionWriteService|IntegrityError|ProgrammingError|SQLAlchemy)/i.test(
    error ?? ''
  )
}

function isCommitFailure(session: CsvImportSession, error?: string | null): boolean {
  if (session.failed_operation === 'commit') return true
  if (session.failed_operation === 'analysis') return false
  return (
    (session.counts.committed ?? 0) > 0 ||
    isCrossCurrencySettlementFailure(error) ||
    isTechnicalImportFailure(error)
  )
}

function userFacingImportFailure(session: CsvImportSession, error?: string | null): string {
  if (isCommitFailure(session, error)) {
    const committed = session.counts.committed ?? 0
    const pending = pendingTransactionCount(session)
    if (committed > 0) {
      return `${transactionLabel(committed)} were already imported. Your staged corrections were preserved; return to review and import the remaining ${transactionLabel(pending)}.`
    }
    return 'Vestry paused while posting this import. Your reviewed rows and corrections were preserved; return to review and try the import again.'
  }
  if (!error) return 'Vestry could not finish analyzing this file.'
  if (isTechnicalImportFailure(error)) {
    return 'Vestry could not finish analyzing this file. Your source file is unchanged.'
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

function proposalAssignmentOptions(matches: CsvImportEntityMatch[]): CsvImportAssignmentOption[] {
  const seen = new Set<string>()
  const options: CsvImportAssignmentOption[] = []
  for (const match of matches) {
    const proposalKey = match.proposal_key ?? ''
    if (match.resolution !== 'create' || !proposalKey || seen.has(proposalKey)) continue
    seen.add(proposalKey)
    const name = match.entity_name?.trim() || match.source_value
    options.push({
      id: `proposal:${proposalKey}`,
      name,
      path: match.path?.length ? match.path.join(' / ') : null,
      type: match.entity_type ?? null,
      proposal_key: proposalKey,
    })
  }
  return options
}

function PrefillPill({
  children,
  confirmLabel,
  dismissLabel,
  disabled,
  onConfirm,
  onDismiss,
}: {
  children: ReactNode
  confirmLabel: string
  dismissLabel: string
  disabled?: boolean
  onConfirm: () => void
  onDismiss: () => void
}) {
  return (
    <span className="inline-flex h-6 shrink-0 items-center gap-1 rounded-full border border-dashed border-zinc-300 bg-white pl-2.5 pr-1 text-[12px] font-medium text-zinc-700">
      {children}
      <span className="ml-0.5 flex items-center">
        <button
          type="button"
          aria-label={confirmLabel}
          title={confirmLabel}
          disabled={disabled}
          onClick={onConfirm}
          className="grid size-5 place-items-center rounded-full text-zinc-400 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 active:scale-[0.94] disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Tick02Icon} size={12} strokeWidth={2} aria-hidden />
        </button>
        <button
          type="button"
          aria-label={dismissLabel}
          title={dismissLabel}
          disabled={disabled}
          onClick={onDismiss}
          className="grid size-5 place-items-center rounded-full text-zinc-400 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 active:scale-[0.94] disabled:pointer-events-none disabled:opacity-40"
        >
          <HugeiconsIcon icon={Cancel01Icon} size={11} strokeWidth={2} aria-hidden />
        </button>
      </span>
    </span>
  )
}

const TRANSACTION_TYPE_OPTIONS: Array<{ value: CsvImportRowTransactionType; label: string }> = [
  { value: 'expense', label: 'Expense' },
  { value: 'income', label: 'Income' },
  { value: 'transfer', label: 'Transfer' },
]

/** Transaction type control: dashed until chosen, then solid editable pill. */
function TransactionTypeSelect({
  row,
  pending,
  onUpdateTransactionType,
}: {
  row: CsvImportRow
  pending: boolean
  onUpdateTransactionType: (transactionType: CsvImportRowTransactionType) => void
}) {
  const value =
    row.transaction_type === 'expense' ||
    row.transaction_type === 'income' ||
    row.transaction_type === 'transfer'
      ? row.transaction_type
      : ''
  const filled = Boolean(value)
  const displayLabel =
    TRANSACTION_TYPE_OPTIONS.find((option) => option.value === value)?.label ?? 'Choose type'
  return (
    <span
      className={cn(
        'relative inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-white py-0 pl-2.5 pr-2 text-[12px] font-medium transition-[border-color,background-color,color] has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-zinc-200',
        filled
          ? 'border-[0.5px] border-black/[0.08] text-zinc-700 hover:bg-zinc-50'
          : 'border border-dashed border-zinc-300 text-zinc-500 hover:border-zinc-400',
        pending && 'pointer-events-none opacity-40'
      )}
    >
      {/* Visible label + chevron size the pill; native select stays a transparent hit target. */}
      <span className="pointer-events-none whitespace-nowrap">{displayLabel}</span>
      <HugeiconsIcon
        icon={ArrowDown01Icon}
        size={11}
        strokeWidth={1.7}
        className="pointer-events-none shrink-0 text-zinc-700"
        aria-hidden
      />
      <select
        value={value}
        disabled={pending}
        aria-label={`Transaction type for row ${row.row_number}`}
        data-testid={`csv-row-${row.id}-transaction-type`}
        onChange={(event) => {
          const next = event.target.value
          if (next === 'expense' || next === 'income' || next === 'transfer') {
            onUpdateTransactionType(next)
          }
        }}
        className="absolute inset-0 cursor-pointer opacity-0 disabled:cursor-not-allowed"
      >
        <option value="" disabled>
          Choose type
        </option>
        {TRANSACTION_TYPE_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </span>
  )
}

function RowDetail({
  row,
  pageRows = [],
  pending,
  reduceMotion,
  ledgerAccountsState,
  categoryOptions,
  onDecision,
  onAssignEntity,
  proposedAccountOptions = [],
  onUpdateCurrency,
  onUpdateSettlement,
  onUpdateTransactionType,
  onDuplicateDecision,
  onAcceptSuggestionRun,
  onRejectSuggestion,
}: {
  row: CsvImportRow
  /** Current page rows — used to hydrate Related transfer-pair details. */
  pageRows?: CsvImportRow[]
  pending: boolean
  reduceMotion: boolean
  ledgerAccountsState: LedgerAccountsState
  categoryOptions: CategoryRecord[]
  onDecision: (decision: 'include' | 'exclude') => void
  onAssignEntity: (field: CsvImportAssignmentField, option: CsvImportAssignmentOption) => void
  proposedAccountOptions?: CsvImportAssignmentOption[]
  onUpdateCurrency: (currency: string) => void
  onUpdateSettlement: (amount: number, currency: string) => void
  onUpdateTransactionType: (transactionType: CsvImportRowTransactionType) => void
  onDuplicateDecision: (
    decision: 'not_duplicate' | 'confirmed_duplicate',
    matchTransactionId?: string | null
  ) => void
  onAcceptSuggestionRun: (runId: string) => void
  onRejectSuggestion: (itemId: string) => void
}) {
  const [settlementEditing, setSettlementEditing] = useState(false)
  const [settlementAmount, setSettlementAmount] = useState('')
  const [settlementCurrency, setSettlementCurrency] = useState('')
  const [currencyPrefillDismissed, setCurrencyPrefillDismissed] = useState(false)
  const [settlementPrefillDismissed, setSettlementPrefillDismissed] = useState(false)
  const {
    accounts: ledgerAccounts,
    metaFor: accountMetaFor,
    metaForName: accountMetaForName,
  } = ledgerAccountsState
  useEffect(() => {
    setSettlementEditing(false)
    setSettlementAmount('')
    setSettlementCurrency('')
    setCurrencyPrefillDismissed(false)
    setSettlementPrefillDismissed(false)
  }, [row.id])
  const percent = confidencePercent(row.confidence)
  const readinessBlockers = rowReadiness(row).blockers
  const reasons = rowReasons(row)
  const transfer = row.transaction_type === 'transfer'
  const duplicateLabel =
    row.duplicate_status === 'none'
      ? 'No match found'
      : row.duplicate_status === 'exact'
        ? 'Exact match'
        : 'Possible match'
  const classification =
    row.semantic?.classification?.replaceAll('_', ' ') || row.transaction_type || 'Not detected'
  // A precision / unsupported-currency issue means the detected currency is
  // wrong ("adjust the amount or currency") — skip the confirm pill and open
  // the picker directly; the currency is the user's lever since row amounts
  // come from the file. Plain currency confirmations keep the prefill flow.
  const currencyNeedsChange = reasons.some(
    (reason) =>
      (reason.code === 'amount_precision' && reason.field === 'amount') ||
      (reason.code === 'unsupported_currency' && reason.field === 'currency')
  )
  const needsRowCurrency =
    !row.currency || currencyNeedsChange || reasons.some((reason) => reason.field === 'currency')
  const categoryResolved = Boolean(row.category)
  const categorySuggestion = row.suggestions?.find(
    (suggestion) => suggestion.field === 'category' && suggestion.status === 'resolved'
  )
  const typeSuggestion = row.suggestions?.find(
    (suggestion) => suggestion.field === 'transaction_type' && suggestion.status === 'resolved'
  )
  const destinationSuggestion = row.suggestions?.find(
    (suggestion) => suggestion.field === 'counter_account' && suggestion.status === 'resolved'
  )
  const currencySuggestion = row.suggestions?.find(
    (suggestion) => suggestion.field === 'currency' && suggestion.status === 'resolved'
  )
  const settlementSuggestion = row.suggestions?.find(
    (suggestion) =>
      suggestion.field === 'settlement_confirmation' && suggestion.status === 'resolved'
  )
  const suggestedCategoryName =
    typeof categorySuggestion?.proposed_value.name === 'string'
      ? categorySuggestion.proposed_value.name
      : null
  const proposedTransactionType = typeSuggestion?.proposed_value.value
  const suggestedTransactionType =
    proposedTransactionType === 'expense' ||
    proposedTransactionType === 'income' ||
    proposedTransactionType === 'transfer'
      ? proposedTransactionType
      : null
  const suggestedTransactionTypeLabel = suggestedTransactionType
    ? (TRANSACTION_TYPE_OPTIONS.find((option) => option.value === suggestedTransactionType)?.label ??
      suggestedTransactionType)
    : null
  const suggestedDestinationName =
    typeof destinationSuggestion?.proposed_value.name === 'string'
      ? destinationSuggestion.proposed_value.name
      : null
  const suggestedDestinationId =
    typeof destinationSuggestion?.proposed_value.id === 'string'
      ? destinationSuggestion.proposed_value.id
      : null
  const suggestedDestinationCurrency =
    typeof destinationSuggestion?.proposed_value.currency === 'string'
      ? destinationSuggestion.proposed_value.currency
      : null
  const proposedCurrency = currencySuggestion?.proposed_value.value
  const suggestedCurrency = typeof proposedCurrency === 'string' ? proposedCurrency : null
  const currencyIssue = fieldFlag(reasons, readinessBlockers, 'currency')
  const settlementIssue = fieldFlag(reasons, readinessBlockers, 'settlement')
  const amountIssue = fieldFlag(reasons, readinessBlockers, 'amount')
  const amountRowIssue = settlementIssue ?? amountIssue ?? currencyIssue
  const accountIssue = fieldFlag(reasons, readinessBlockers, 'account')
  const destinationIssue = transfer
    ? fieldFlag(reasons, readinessBlockers, 'counter_account')
    : undefined
  const directionIssue = fieldFlag(reasons, readinessBlockers, 'direction')
  // Category presence satisfies missing_category; ignore stale readiness blockers
  // that can linger between optimistic assign and the silent rows refetch.
  const categoryIssue = !transfer
    ? fieldFlag(reasons, row.category?.name ? [] : readinessBlockers, 'category')
    : undefined
  // Ledger is_leaf decides whether refine is offered — not path length.
  // See subcategoryRefineOptions.
  const subcategoryOptions = useMemo(
    () => subcategoryRefineOptions(row.category, categoryOptions),
    [categoryOptions, row.category]
  )
  const openSettlementEditor = () => {
    setSettlementCurrency(row.settled_currency ?? row.currency ?? '')
    setSettlementAmount(
      row.settled_amount !== null && row.settled_amount !== undefined
        ? String(Math.abs(row.settled_amount))
        : ''
    )
    setSettlementEditing(true)
  }
  const settlementSaveReady =
    !pending &&
    Boolean(settlementCurrency) &&
    Number.isFinite(Number(settlementAmount)) &&
    Number(settlementAmount) > 0
  const saveSettlement = () => {
    if (!settlementSaveReady) return
    onUpdateSettlement(Number(settlementAmount), settlementCurrency)
    setSettlementEditing(false)
  }
  const needsSettlementConfirm = reasons.some(
    (reason) => reason.code === 'settlement_confirmation_required'
  )
  const suggestedSettledAmount =
    row.settled_amount !== null && row.settled_amount !== undefined
      ? Math.abs(row.settled_amount)
      : null
  const suggestedSettledCurrency = row.settled_currency ?? null
  const currencyControl = currencySuggestion && suggestedCurrency ? (
    <PrefillPill
      confirmLabel={`Accept suggested currency ${suggestedCurrency} and the other fixes in this run`}
      dismissLabel={`Reject suggested currency ${suggestedCurrency}`}
      disabled={pending}
      onConfirm={() => onAcceptSuggestionRun(currencySuggestion.run_id)}
      onDismiss={() => onRejectSuggestion(currencySuggestion.id)}
    >
      <CurrencyFlag code={suggestedCurrency} variant="small" className="size-3" />
      <span>{suggestedCurrency}</span>
    </PrefillPill>
  ) : row.currency && !currencyPrefillDismissed && !currencyNeedsChange ? (
      <PrefillPill
        confirmLabel={`Confirm currency ${row.currency} for row ${row.row_number}`}
        dismissLabel={`Clear suggested currency for row ${row.row_number}`}
        disabled={pending}
        onConfirm={() => {
          if (!row.currency) return
          // Leave the pill immediately so confirm doesn't flash Prefill→refetch→MoneyParts.
          setCurrencyPrefillDismissed(true)
          onUpdateCurrency(row.currency)
        }}
        onDismiss={() => setCurrencyPrefillDismissed(true)}
      >
        <CurrencyFlag code={row.currency} variant="small" className="size-3" />
        <span>{row.currency}</span>
      </PrefillPill>
    ) : (
      <CurrencyPicker
        id={`csv-row-${row.id}-currency`}
        value={currencyPrefillDismissed ? '' : (row.currency ?? '')}
        currencyCodes={CURRENCY_CODES}
        userCurrencyCodes={[row.currency ?? ''].filter(Boolean)}
        disabled={pending}
        variant="pill"
        dashed={currencyPrefillDismissed || !row.currency}
        ariaLabel={`Currency for row ${row.row_number}`}
        onValueChange={onUpdateCurrency}
      />
    )
  return (
    <TransactionReviewDetailShell
      itemKey={row.id}
      reduceMotion={reduceMotion}
      summaryTestId="csv-row-detail-summary"
      headerStart={
        <>
          <span className="shrink-0">
            <ConfidenceMeter
              level={confidenceLevel(row.confidence)}
              percent={percent}
              showPercent={false}
              title={`${percent}% confidence`}
              aria-label={`${percent}% confidence`}
            />
          </span>
          <div className="flex min-w-0 items-center gap-1">
            <h2 className="min-w-0 text-pretty break-words text-[15px] font-medium leading-5 tracking-[-0.015em] text-zinc-950 [overflow-wrap:anywhere]">
              {rowTitle(row)}
            </h2>
            {row.recurring ? (
              <span
                aria-label={`${row.recurring.occurrences} recurring occurrences`}
                className="inline-flex h-5 shrink-0 items-center gap-1 rounded-full bg-zinc-100 px-1.5 text-[11px] tabular-nums text-zinc-600"
              >
                {row.recurring.occurrences.toLocaleString()}
                <HugeiconsIcon
                  icon={RepeatIcon}
                  size={11}
                  strokeWidth={1.6}
                  className="text-zinc-400"
                  aria-hidden
                />
              </span>
            ) : null}
          </div>
        </>
      }
      headerEnd={<RowStatusRing row={row} />}
    >
        <section aria-labelledby="csv-row-properties-title">
          <h3 id="csv-row-properties-title" className="mb-2 text-[12px] font-medium text-zinc-500">
            Properties
          </h3>
          <dl className="space-y-0.5">
            {row.recurring ? (
              <DetailPropertyRow
                label="Recurring"
                icon={<HugeiconsIcon icon={RepeatIcon} size={14} strokeWidth={1.7} />}
              >
                <span className="text-[13px] text-zinc-700">
                  {row.recurring.cadence.charAt(0).toUpperCase() + row.recurring.cadence.slice(1)}
                </span>
              </DetailPropertyRow>
            ) : null}
            <DetailPropertyRow
              label={transfer ? 'Amounts' : 'Amount'}
              icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
            >
              {transfer ? (
                <span className="flex w-full min-w-0 items-center gap-2 tabular-nums">
                  <span className="flex min-w-0 items-center gap-2">
                    {row.amount !== null && row.amount !== undefined ? (
                      needsRowCurrency ? (
                        <>
                          <span className="truncate">
                            {Math.abs(row.amount).toLocaleString('en-US', {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                          </span>
                          {currencyControl}
                        </>
                      ) : row.currency ? (
                        <span className="truncate">
                          <MoneyParts
                            amount={Math.abs(row.amount)}
                            currency={row.currency}
                            options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                          />
                        </span>
                      ) : (
                        'Amount not detected'
                      )
                    ) : (
                      'Amount not detected'
                    )}
                  </span>
                  <HugeiconsIcon
                    icon={ArrowLeftRightIcon}
                    size={12}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                  <span className="min-w-0">
                    {!settlementEditing &&
                    needsSettlementConfirm &&
                    !settlementPrefillDismissed &&
                    suggestedSettledAmount !== null &&
                    suggestedSettledCurrency ? (
                      <PrefillPill
                        confirmLabel={
                          settlementSuggestion
                            ? `Accept received amount ${suggestedSettledAmount} ${suggestedSettledCurrency} and the other fixes in this run`
                            : `Confirm received amount ${suggestedSettledAmount} ${suggestedSettledCurrency} for row ${row.row_number}`
                        }
                        dismissLabel={
                          settlementSuggestion
                            ? `Reject suggested received amount for row ${row.row_number}`
                            : `Clear suggested received amount for row ${row.row_number}`
                        }
                        disabled={pending}
                        onConfirm={() => {
                          if (settlementSuggestion) {
                            onAcceptSuggestionRun(settlementSuggestion.run_id)
                            return
                          }
                          // Do NOT dismiss here — that hid the filled amount and
                          // fell through to "+ Received amount". Confirm keeps the
                          // values and clears the soft issue via onUpdateSettlement.
                          onUpdateSettlement(suggestedSettledAmount, suggestedSettledCurrency)
                        }}
                        onDismiss={() => {
                          if (settlementSuggestion) {
                            onRejectSuggestion(settlementSuggestion.id)
                            return
                          }
                          setSettlementPrefillDismissed(true)
                        }}
                      >
                        <MoneyParts
                          amount={suggestedSettledAmount}
                          currency={suggestedSettledCurrency}
                          options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                        />
                      </PrefillPill>
                    ) : !settlementEditing &&
                      row.settled_amount !== null &&
                      row.settled_amount !== undefined &&
                      row.settled_currency &&
                      !settlementPrefillDismissed ? (
                      <button
                        type="button"
                        disabled={pending}
                        onClick={openSettlementEditor}
                        aria-label={`Edit received amount for row ${row.row_number}`}
                        className={metaPillClassName(
                          true,
                          'tabular-nums text-zinc-700 hover:text-zinc-900'
                        )}
                      >
                        <MoneyParts
                          amount={Math.abs(row.settled_amount)}
                          currency={row.settled_currency}
                          options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                        />
                      </button>
                    ) : settlementEditing ? (
                      <span className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min="0"
                          step="any"
                          value={settlementAmount}
                          disabled={pending}
                          onChange={(event) => setSettlementAmount(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') {
                              event.preventDefault()
                              saveSettlement()
                              return
                            }
                            if (event.key === 'Escape') {
                              event.preventDefault()
                              setSettlementEditing(false)
                            }
                          }}
                          aria-label={`Received amount for row ${row.row_number}`}
                          placeholder="Amount"
                          className={cn(
                            'h-6 w-24 rounded-full bg-white px-2.5 text-[12px] text-zinc-700 outline-none focus-visible:ring-2 focus-visible:ring-zinc-200',
                            settlementAmount
                              ? 'border-[0.5px] border-black/[0.08]'
                              : 'border border-dashed border-zinc-300'
                          )}
                        />
                        <CurrencyPicker
                          id={`csv-row-${row.id}-settled-currency`}
                          value={settlementCurrency}
                          currencyCodes={CURRENCY_CODES}
                          userCurrencyCodes={[
                            row.currency ?? '',
                            row.settled_currency ?? '',
                          ].filter(Boolean)}
                          disabled={pending}
                          variant="pill"
                          dashed={!settlementCurrency}
                          ariaLabel={`Received currency for row ${row.row_number}`}
                          onValueChange={(currency) => {
                            setSettlementCurrency(currency)
                            if (
                              currency &&
                              currency === row.currency &&
                              !settlementAmount &&
                              row.amount !== null &&
                              row.amount !== undefined
                            ) {
                              setSettlementAmount(String(Math.abs(row.amount)))
                            }
                          }}
                        />
                        <button
                          type="button"
                          disabled={!settlementSaveReady}
                          onClick={saveSettlement}
                          className="h-6 rounded-full bg-zinc-900 px-2.5 text-[12px] font-medium text-white transition-[background-color,transform] hover:bg-zinc-700 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40"
                        >
                          Save
                        </button>
                        {row.settled_amount !== null && row.settled_amount !== undefined ? (
                          <button
                            type="button"
                            disabled={pending}
                            onClick={() => setSettlementEditing(false)}
                            className="h-6 cursor-pointer rounded-full px-2 text-[12px] text-zinc-500 transition-colors hover:text-zinc-700 disabled:pointer-events-none"
                          >
                            Cancel
                          </button>
                        ) : null}
                      </span>
                    ) : (
                      <AddValuePill
                        label="Received amount"
                        ariaLabel={`Add received amount for row ${row.row_number}`}
                        disabled={pending}
                        onClick={openSettlementEditor}
                      />
                    )}
                  </span>
                  {amountRowIssue ? (
                    <FieldIssueIcon
                      message={amountRowIssue.message}
                      blocker={amountRowIssue.blocker}
                    />
                  ) : null}
                </span>
              ) : row.amount !== null && row.amount !== undefined ? (
                needsRowCurrency ? (
                  <span className="flex w-full min-w-0 items-center gap-2 tabular-nums">
                    <span className="truncate">
                      {row.amount.toLocaleString('en-US', {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </span>
                    {currencyControl}
                    {amountRowIssue ? (
                      <FieldIssueIcon
                        message={amountRowIssue.message}
                        blocker={amountRowIssue.blocker}
                      />
                    ) : null}
                  </span>
                ) : row.currency ? (
                  <span className="flex w-full min-w-0 items-center gap-2 tabular-nums">
                    <MoneyParts
                      amount={row.amount}
                      currency={row.currency}
                      options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                    />
                    {amountRowIssue ? (
                      <FieldIssueIcon
                        message={amountRowIssue.message}
                        blocker={amountRowIssue.blocker}
                      />
                    ) : null}
                  </span>
                ) : (
                  'Amount not detected'
                )
              ) : (
                'Amount not detected'
              )}
            </DetailPropertyRow>
            <DetailPropertyRow
              label="Date"
              icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            >
              {formatDate(row.date)}
            </DetailPropertyRow>
            <DetailPropertyRow
              label={transfer ? 'Accounts' : 'Account'}
              icon={<HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />}
            >
              {transfer ? (
                <span className="flex w-full min-w-0 items-center gap-2">
                  <AccountAssignmentPicker
                    label={row.account ? entityName(row.account) : 'Add account'}
                    filled={Boolean(row.account)}
                    leading={
                      row.account ? (
                        <AccountNetworkMark account={accountMetaFor(row.account)} />
                      ) : undefined
                    }
                    meta={
                      row.account
                        ? formatMaskedCardLast4(accountMetaFor(row.account)?.card_last4)
                        : null
                    }
                    ariaLabel={`Set source account for row ${row.row_number}`}
                    disabled={pending}
                    accounts={ledgerAccounts}
                    proposedOptions={proposedAccountOptions}
                    disabledAccountId={accountMetaFor(row.counter_account)?.id ?? null}
                    onSelect={(option) => onAssignEntity('account', option)}
                  />
                  <HugeiconsIcon
                    icon={ArrowLeftRightIcon}
                    size={12}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                  {destinationSuggestion && suggestedDestinationName ? (
                    <PrefillPill
                      confirmLabel={`Accept AI destination account ${suggestedDestinationName} and the other fixes in this run`}
                      dismissLabel={`Reject AI destination account ${suggestedDestinationName}`}
                      disabled={pending}
                      onConfirm={() => onAcceptSuggestionRun(destinationSuggestion.run_id)}
                      onDismiss={() => onRejectSuggestion(destinationSuggestion.id)}
                    >
                      <AccountNetworkMark
                        account={accountMetaFor({
                          id: suggestedDestinationId,
                          name: suggestedDestinationName,
                        })}
                      />
                      <span>{suggestedDestinationName}</span>
                      {suggestedDestinationCurrency ? (
                        <span className="font-normal text-zinc-400">
                          {suggestedDestinationCurrency}
                        </span>
                      ) : null}
                    </PrefillPill>
                  ) : (
                    <AccountAssignmentPicker
                      label={row.counter_account ? entityName(row.counter_account) : 'Add account'}
                      filled={Boolean(row.counter_account)}
                      leading={
                        row.counter_account ? (
                          <AccountNetworkMark account={accountMetaFor(row.counter_account)} />
                        ) : undefined
                      }
                      meta={
                        row.counter_account
                          ? formatMaskedCardLast4(accountMetaFor(row.counter_account)?.card_last4)
                          : null
                      }
                      ariaLabel={`Set destination account for row ${row.row_number}`}
                      disabled={pending}
                      accounts={ledgerAccounts}
                      proposedOptions={proposedAccountOptions}
                      disabledAccountId={accountMetaFor(row.account)?.id ?? null}
                      onSelect={(option) => onAssignEntity('counter_account', option)}
                    />
                  )}
                  {accountIssue || destinationIssue ? (
                    <FieldIssueIcon
                      message={
                        (accountIssue ?? destinationIssue)?.message ??
                        'Choose accounts for this transfer.'
                      }
                      blocker={Boolean(accountIssue?.blocker || destinationIssue?.blocker)}
                    />
                  ) : null}
                </span>
              ) : (
                <span className="flex w-full min-w-0 items-center gap-2">
                  <AccountAssignmentPicker
                    label={row.account ? entityName(row.account) : 'Add account'}
                    filled={Boolean(row.account)}
                    leading={
                      row.account ? (
                        <AccountNetworkMark account={accountMetaFor(row.account)} />
                      ) : undefined
                    }
                    meta={
                      row.account
                        ? formatMaskedCardLast4(accountMetaFor(row.account)?.card_last4)
                        : null
                    }
                    ariaLabel={`Set account for row ${row.row_number}`}
                    disabled={pending}
                    accounts={ledgerAccounts}
                    proposedOptions={proposedAccountOptions}
                    onSelect={(option) => onAssignEntity('account', option)}
                  />
                  {accountIssue ? (
                    <FieldIssueIcon message={accountIssue.message} blocker={accountIssue.blocker} />
                  ) : null}
                </span>
              )}
            </DetailPropertyRow>
            <DetailPropertyRow
              label="Classification"
              icon={<HugeiconsIcon icon={Tag01Icon} size={14} strokeWidth={1.7} />}
            >
              <span className="flex w-full min-w-0 items-center gap-2">
                {typeSuggestion && suggestedTransactionTypeLabel ? (
                  <PrefillPill
                    confirmLabel={`Accept AI transaction type ${suggestedTransactionTypeLabel} and the other fixes in this run`}
                    dismissLabel={`Reject AI transaction type ${suggestedTransactionTypeLabel}`}
                    disabled={pending}
                    onConfirm={() => onAcceptSuggestionRun(typeSuggestion.run_id)}
                    onDismiss={() => onRejectSuggestion(typeSuggestion.id)}
                  >
                    <span>{suggestedTransactionTypeLabel}</span>
                  </PrefillPill>
                ) : (
                  <TransactionTypeSelect
                    row={row}
                    pending={pending}
                    onUpdateTransactionType={onUpdateTransactionType}
                  />
                )}
                {!typeSuggestion &&
                row.semantic?.classification &&
                row.semantic.classification.replaceAll('_', ' ') !== row.transaction_type ? (
                  <span className="truncate text-[12px] text-zinc-400">{classification}</span>
                ) : null}
                {directionIssue ? (
                  <FieldIssueIcon
                    message={directionIssue.message}
                    blocker={directionIssue.blocker}
                  />
                ) : null}
              </span>
            </DetailPropertyRow>
          </dl>
        </section>

        {!transfer ? (
          <section className="mt-8" aria-labelledby="csv-row-category-title">
            <h3 id="csv-row-category-title" className="mb-2 text-[12px] font-medium text-zinc-500">
              Category
            </h3>
            {categoryResolved && row.category ? (
              <div className="flex w-full min-w-0 items-start gap-2">
                <div className="min-w-0 flex-1">
                  {subcategoryOptions.length > 0 ? (
                    // Non-leaf parent: force tree layout so "+ Add subcategory"
                    // sits on the child branch (path is often a single segment).
                    <div className="px-1">
                      <div className="flex min-h-7 items-center gap-2 text-[13px] text-zinc-700">
                        <CategoryPicker
                          value={row.category.id ?? ''}
                          categories={categoryOptions}
                          allowClear={false}
                          disabled={pending}
                          onValueChange={(categoryId) => {
                            const category = categoryOptions.find((item) => item.id === categoryId)
                            if (!category) return
                            onAssignEntity('category', {
                              id: category.id,
                              name: category.name,
                              path: category.full_path || category.name,
                              type: String(category.type),
                            })
                          }}
                          trigger={
                            <MetaFilledPill
                              label={row.category.name}
                              leading={
                                <span className="flex size-4 shrink-0 items-center justify-center">
                                  <CategoryTreeMarker
                                    color={defaultColorForName(row.category.name)}
                                    group
                                  />
                                </span>
                              }
                              aria-label={`Change category for row ${row.row_number}`}
                              disabled={pending}
                            />
                          }
                        />
                      </div>
                      <div className="relative mt-1.5 flex min-h-7 items-center gap-2 pl-[26px] text-[13px] text-zinc-700">
                        <CategoryTreeChildConnector
                          isLast
                          showEndMask={false}
                          connectorClassName="left-[7.5px] top-1/2 h-3.5 w-2 -translate-y-full rounded-bl-[8px]"
                        />
                        <CategoryPicker
                          value=""
                          categories={subcategoryOptions}
                          allowClear={false}
                          disabled={pending}
                          onValueChange={(categoryId) => {
                            const category = subcategoryOptions.find(
                              (item) => item.id === categoryId
                            )
                            if (!category) return
                            onAssignEntity('category', {
                              id: category.id,
                              name: category.name,
                              path: category.full_path || category.name,
                              type: String(category.type),
                            })
                          }}
                          trigger={
                            <DashedAddPill
                              label="Add subcategory"
                              aria-label={`Choose a subcategory for row ${row.row_number}`}
                              disabled={pending}
                            />
                          }
                        />
                      </div>
                    </div>
                  ) : (
                    <CategoryPathPreview
                      category={row.category}
                      parentTestId="csv-category-parent-pill"
                      leafSlot={
                        <CategoryPicker
                          value={row.category.id ?? ''}
                          categories={categoryOptions}
                          allowClear={false}
                          disabled={pending}
                          onValueChange={(categoryId) => {
                            const category = categoryOptions.find((item) => item.id === categoryId)
                            if (!category) return
                            onAssignEntity('category', {
                              id: category.id,
                              name: category.name,
                              path: category.full_path || category.name,
                              type: String(category.type),
                            })
                          }}
                          trigger={
                            <MetaFilledPill
                              label={
                                row.category.path?.length
                                  ? row.category.path[row.category.path.length - 1] ||
                                    row.category.name
                                  : row.category.name
                              }
                              leading={
                                <span className="flex size-4 shrink-0 items-center justify-center">
                                  <CategoryTreeMarker
                                    color={defaultColorForName(
                                      row.category.path?.at(-1) || row.category.name
                                    )}
                                  />
                                </span>
                              }
                              aria-label={`Change category for row ${row.row_number}`}
                              disabled={pending}
                            />
                          }
                        />
                      }
                    />
                  )}
                </div>
                {categoryIssue ? (
                  <FieldIssueIcon message={categoryIssue.message} blocker={categoryIssue.blocker} />
                ) : null}
              </div>
            ) : categorySuggestion && suggestedCategoryName ? (
              <div className="flex min-h-7 w-full items-center gap-2 px-1">
                <PrefillPill
                  confirmLabel={`Accept AI category ${suggestedCategoryName} and the other fixes in this run`}
                  dismissLabel={`Reject AI category ${suggestedCategoryName}`}
                  disabled={pending}
                  onConfirm={() => onAcceptSuggestionRun(categorySuggestion.run_id)}
                  onDismiss={() => onRejectSuggestion(categorySuggestion.id)}
                >
                  <CategoryTreeMarker color={defaultColorForName(suggestedCategoryName)} />
                  <span>{suggestedCategoryName}</span>
                </PrefillPill>
                {categoryIssue ? (
                  <FieldIssueIcon message={categoryIssue.message} blocker={categoryIssue.blocker} />
                ) : null}
              </div>
            ) : (
              <div className="flex w-full min-h-7 items-center gap-2 px-1">
                <CategoryPicker
                  value=""
                  categories={categoryOptions}
                  allowClear={false}
                  disabled={pending}
                  onValueChange={(categoryId) => {
                    const category = categoryOptions.find((item) => item.id === categoryId)
                    if (!category) return
                    onAssignEntity('category', {
                      id: category.id,
                      name: category.name,
                      path: category.full_path || category.name,
                      type: String(category.type),
                    })
                  }}
                  trigger={
                    <DashedAddPill
                      label="Add category"
                      aria-label={`Set category for row ${row.row_number}`}
                      disabled={pending}
                    />
                  }
                />
                {categoryIssue ? (
                  <FieldIssueIcon message={categoryIssue.message} blocker={categoryIssue.blocker} />
                ) : null}
              </div>
            )}
          </section>
        ) : null}

        {reasons.length > 0 ? (
          <section className="mt-8" aria-labelledby="csv-row-review-title">
            <h3 id="csv-row-review-title" className="mb-2 text-[12px] font-medium text-zinc-500">
              Review
            </h3>
            <ul className="space-y-1">
              {reasons.map((reason) => (
                <li
                  key={reason.key}
                  data-issue-code={reason.code}
                  data-issue-field={reason.field ?? undefined}
                  className="flex min-h-10 items-center gap-2.5 rounded-md px-1 text-[13px] leading-5 text-zinc-600"
                >
                  <HugeiconsIcon
                    icon={AlertCircleIcon}
                    size={14}
                    strokeWidth={1.7}
                    className="shrink-0 text-amber-500"
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1 text-pretty">{reason.message}</span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <section className="mt-8" aria-labelledby="csv-row-actions-title">
          <h3 id="csv-row-actions-title" className="mb-2 text-[12px] font-medium text-zinc-500">
            Actions
          </h3>
          <div className="flex min-h-9 items-center justify-between gap-3">
            <label
              htmlFor={`csv-row-${row.id}-include`}
              className="min-w-0 text-[13px] leading-5 text-zinc-700"
            >
              {row.decision === 'include' ? 'Include row' : 'Exclude row'}
            </label>
            <Switch
              id={`csv-row-${row.id}-include`}
              checked={row.decision === 'include'}
              disabled={pending}
              onCheckedChange={(checked) => onDecision(checked ? 'include' : 'exclude')}
              aria-label="Include row"
              className={cn(
                'h-4 w-7 focus-visible:ring-0 focus-visible:ring-offset-0',
                'data-[state=checked]:bg-zinc-900 data-[state=unchecked]:bg-zinc-200',
                '[&>span]:h-3 [&>span]:w-3 [&>span]:shadow-sm',
                '[&>span[data-state=checked]]:translate-x-3',
                '[&>span[data-state=unchecked]]:translate-x-0'
              )}
            />
          </div>
        </section>

        {(row.semantic?.related_row_numbers.length ?? 0) > 0 || row.duplicate_status !== 'none' ? (
          <section className="mt-8" aria-labelledby="csv-row-related-title">
            <h3 id="csv-row-related-title" className="mb-2 text-[12px] font-medium text-zinc-500">
              Related
            </h3>
            <div className="space-y-0.5">
              {row.semantic?.related_row_numbers.map((rowNumber) => {
                const related = pageRows.find((item) => item.row_number === rowNumber) ?? null
                const sourceLabel =
                  row.semantic?.source_account?.trim() ||
                  (transfer && row.account ? entityName(row.account) : null)
                const destinationLabel =
                  row.semantic?.destination_account?.trim() ||
                  (transfer && row.counter_account ? entityName(row.counter_account) : null)
                const sourceMeta =
                  (transfer ? accountMetaFor(row.account) : null) ?? accountMetaForName(sourceLabel)
                const destinationMeta =
                  (transfer ? accountMetaFor(row.counter_account) : null) ??
                  accountMetaForName(destinationLabel)
                const relatedAmount =
                  related?.amount !== null && related?.amount !== undefined && related.currency
                    ? related
                    : null
                const factParts = [
                  related?.description?.trim() || null,
                  related?.date ? formatDate(related.date) : null,
                ].filter((part): part is string => Boolean(part))
                const reason = row.semantic?.reason?.trim() || null
                const pairLabel = transfer ? 'Transfer pair' : 'Related row'
                const showAccountFlow = Boolean(sourceLabel || destinationLabel)
                return (
                  <div
                    key={rowNumber}
                    className="flex min-h-10 items-start gap-2.5 rounded-md text-[13px] text-zinc-700"
                  >
                    <span className="mt-0.5 grid size-4 shrink-0 place-items-center text-zinc-400">
                      <HugeiconsIcon
                        icon={transfer ? ArrowLeftRightIcon : ArrowRight01Icon}
                        size={14}
                        strokeWidth={1.7}
                        aria-hidden
                      />
                    </span>
                    <span className="min-w-0 flex-1 space-y-1 py-0.5">
                      <span className="block truncate">
                        {pairLabel}
                        {' · '}
                        <span className="tabular-nums">CSV row {rowNumber}</span>
                      </span>
                      {showAccountFlow ? (
                        <span className="flex min-w-0 flex-wrap items-center gap-1.5">
                          {sourceLabel ? (
                            <AccountCardPill
                              value={sourceMeta?.name ?? sourceLabel}
                              accountName={sourceMeta?.name ?? sourceLabel}
                              cardLast4={sourceMeta?.card_last4}
                              network={sourceMeta?.card_network}
                              variant="account"
                              size="xs"
                              className="max-w-full"
                              textClassName="max-w-[10rem] text-zinc-700"
                            />
                          ) : null}
                          {sourceLabel && destinationLabel ? (
                            <HugeiconsIcon
                              icon={transfer ? ArrowLeftRightIcon : ArrowRight01Icon}
                              size={11}
                              strokeWidth={1.7}
                              className="shrink-0 text-zinc-400"
                              aria-hidden
                            />
                          ) : null}
                          {destinationLabel ? (
                            <AccountCardPill
                              value={destinationMeta?.name ?? destinationLabel}
                              accountName={destinationMeta?.name ?? destinationLabel}
                              cardLast4={destinationMeta?.card_last4}
                              network={destinationMeta?.card_network}
                              variant="account"
                              size="xs"
                              className="max-w-full"
                              textClassName="max-w-[10rem] text-zinc-700"
                            />
                          ) : null}
                        </span>
                      ) : null}
                      {factParts.length > 0 || relatedAmount ? (
                        <span className="block truncate text-[12px] tabular-nums text-zinc-500">
                          {factParts.join(' · ')}
                          {relatedAmount ? (
                            <>
                              {factParts.length > 0 ? ' · ' : ''}
                              <MoneyParts
                                amount={Math.abs(relatedAmount.amount as number)}
                                currency={relatedAmount.currency as string}
                                options={{
                                  minimumFractionDigits: 2,
                                  maximumFractionDigits: 2,
                                }}
                              />
                            </>
                          ) : null}
                        </span>
                      ) : null}
                      {reason ? (
                        <span className="block text-pretty text-[12px] leading-5 text-zinc-500">
                          {reason}
                        </span>
                      ) : null}
                    </span>
                  </div>
                )
              })}
              {row.duplicate_status !== 'none'
                ? (row.duplicate_matches?.length ? row.duplicate_matches : [null]).map(
                    (match, index) => {
                      const csvRowNumber = match?.transaction_id.startsWith('csv-row:')
                        ? match.transaction_id.slice('csv-row:'.length)
                        : null
                      const detailParts = match
                        ? [
                            match.description?.trim() || null,
                            match.date ? formatDate(match.date) : null,
                          ].filter((part): part is string => Boolean(part))
                        : []
                      const hasAmount =
                        match?.amount !== null &&
                        match?.amount !== undefined &&
                        Boolean(match?.currency)
                      const matchKey = match?.transaction_id ?? `duplicate-${index}`
                      const matchDecision = match?.decision ?? 'none'
                      return (
                        <div
                          key={matchKey}
                          className="rounded-md px-1 py-2 text-[13px] text-zinc-700"
                          data-testid={`csv-row-${row.id}-duplicate-match-${matchKey}`}
                        >
                          <div className="flex min-h-10 items-start gap-2.5">
                            <span className="mt-0.5 grid size-4 shrink-0 place-items-center text-zinc-400">
                              <HugeiconsIcon
                                icon={
                                  row.duplicate_status === 'exact'
                                    ? CheckmarkCircle02Icon
                                    : AlertCircleIcon
                                }
                                size={14}
                                strokeWidth={1.7}
                                aria-hidden
                              />
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="block truncate">
                                {duplicateLabel}
                                {' · '}
                                {csvRowNumber
                                  ? `CSV row ${csvRowNumber} in this file`
                                  : 'Existing transaction'}
                              </span>
                              {match && (detailParts.length > 0 || hasAmount) ? (
                                <span className="mt-0.5 block truncate text-[12px] tabular-nums text-zinc-500">
                                  {detailParts.join(' · ')}
                                  {hasAmount ? (
                                    <>
                                      {detailParts.length > 0 ? ' · ' : ''}
                                      <MoneyParts
                                        amount={Math.abs(match.amount as number)}
                                        currency={match.currency as string}
                                        options={{
                                          minimumFractionDigits: 2,
                                          maximumFractionDigits: 2,
                                        }}
                                      />
                                    </>
                                  ) : null}
                                  {row.duplicate_status === 'possible'
                                    ? ` · ${confidencePercent(match.confidence)}% similar`
                                    : ''}
                                </span>
                              ) : null}
                              <div
                                className="mt-1.5 flex flex-wrap items-center gap-1.5"
                                data-testid={`csv-row-${row.id}-duplicate-actions-${matchKey}`}
                              >
                                <button
                                  type="button"
                                  aria-pressed={matchDecision === 'not_duplicate'}
                                  disabled={pending || matchDecision === 'not_duplicate'}
                                  onClick={() =>
                                    onDuplicateDecision(
                                      'not_duplicate',
                                      match?.transaction_id ?? null
                                    )
                                  }
                                  className="h-6 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] font-medium text-zinc-700 transition-[background-color,transform] hover:bg-zinc-50 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40 aria-pressed:border-solid aria-pressed:bg-zinc-100"
                                >
                                  Not a duplicate
                                </button>
                                <button
                                  type="button"
                                  aria-pressed={matchDecision === 'confirmed_duplicate'}
                                  disabled={pending || matchDecision === 'confirmed_duplicate'}
                                  onClick={() =>
                                    onDuplicateDecision(
                                      'confirmed_duplicate',
                                      match?.transaction_id ?? null
                                    )
                                  }
                                  className="h-6 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] font-medium text-zinc-700 transition-[background-color,transform] hover:bg-zinc-50 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40 aria-pressed:border-solid aria-pressed:bg-zinc-100"
                                >
                                  Skip as duplicate
                                </button>
                                {matchDecision === 'not_duplicate' ? (
                                  <span className="text-[12px] text-zinc-400">
                                    Kept — marked not a duplicate
                                  </span>
                                ) : matchDecision === 'confirmed_duplicate' ? (
                                  <span className="text-[12px] text-zinc-400">
                                    Excluded as a duplicate
                                  </span>
                                ) : null}
                              </div>
                            </span>
                          </div>
                        </div>
                      )
                    }
                  )
                : null}
            </div>
          </section>
        ) : null}
    </TransactionReviewDetailShell>
  )
}

function FileSetup({
  session,
  rawHeaders,
  previewRows,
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
  previewRows: Record<string, string | null>[]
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
  const debitCreditField = (session.mapping?.fields ?? []).find(
    (field) =>
      field.canonical_field === 'amount' &&
      (field.transformation === 'debit_credit' ||
        session.mapping?.amount_direction === 'debit_credit') &&
      field.source_columns.length >= 2
  )
  const assignmentByHeader = new Map<string, CsvImportCanonicalField>()
  if (debitCreditField) {
    assignmentByHeader.set(mappingEdits.debit || debitCreditField.source_columns[0], 'debit')
    assignmentByHeader.set(mappingEdits.credit || debitCreditField.source_columns[1], 'credit')
  }
  for (const field of session.mapping?.fields ?? []) {
    if (field === debitCreditField) continue
    const header = mappingEdits[field.canonical_field] || field.source_columns[0]
    if (header) assignmentByHeader.set(header, field.canonical_field)
  }
  for (const [canonicalField, header] of Object.entries(mappingEdits) as [
    CsvImportCanonicalField,
    string | undefined,
  ][]) {
    if (!header || mappedCanonicalFields.has(canonicalField)) continue
    if (canonicalField === 'debit' || canonicalField === 'credit') continue
    assignmentByHeader.set(header, canonicalField)
  }
  const assignableFields: CsvImportCanonicalField[] = Array.from(
    new Set([
      ...(debitCreditField ? (['debit', 'credit'] as const) : []),
      ...(session.mapping?.fields ?? [])
        .filter((field) => field !== debitCreditField)
        .map((field) => field.canonical_field),
      ...(session.mapping?.requires_historical_fx_input ? optionalFxFields : []),
    ])
  )
  const mappingColumns = Array.from(new Set([...rawHeaders, ...assignmentByHeader.keys()]))

  const hasSecondarySetup =
    answerableQuestions.length > 0 ||
    reviewOnlyQuestions.length > 0 ||
    (Boolean(session.mapping?.requires_historical_fx_input) && optionalFxFields.length > 0)
  const mappingColumnWidth =
    mappingColumns.length <= 5 ? 200 : mappingColumns.length <= 8 ? 168 : 148
  const mappingGridStyle = {
    gridTemplateColumns: `repeat(${mappingColumns.length}, ${mappingColumnWidth}px)`,
  } as const

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="relative min-h-0 flex-1 overflow-y-auto">
        <div className="flex min-h-full flex-col">
          {hasSecondarySetup ? (
            <div className="shrink-0 border-b border-zinc-100 px-6 py-4 lg:px-10">
              <div className="mx-auto flex w-full max-w-3xl flex-col gap-5">
                {answerableQuestions.length > 0 ? (
                  <section aria-labelledby="csv-setup-questions-title">
                    <h3
                      id="csv-setup-questions-title"
                      className="text-xs font-medium text-zinc-900"
                    >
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
                  <section aria-labelledby="csv-setup-review-title">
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
                  </section>
                ) : null}

                {session.mapping?.requires_historical_fx_input && optionalFxFields.length > 0 ? (
                  <section aria-labelledby="csv-fx-mapping-title">
                    <h3 id="csv-fx-mapping-title" className="text-xs font-medium text-zinc-900">
                      FX settlement
                    </h3>
                    <div className="mt-3 divide-y divide-zinc-100 border-y border-zinc-100">
                      {optionalFxFields.map((field) => (
                        <label
                          key={field}
                          className="grid gap-2 py-3 sm:grid-cols-[180px_minmax(0,1fr)] sm:items-center sm:gap-8"
                        >
                          <span className="text-xs font-medium text-zinc-700">
                            {FIELD_LABELS[field]}
                          </span>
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
              </div>
            </div>
          ) : null}

          {session.mapping?.fields.length && mappingColumns.length ? (
            <section
              aria-labelledby="csv-column-mapping-title"
              className="flex flex-1 flex-col items-center justify-center px-6 py-16 lg:px-12 lg:py-20"
            >
              <div className="mb-10 max-w-xl text-center">
                <h2
                  id="csv-column-mapping-title"
                  className="text-[28px] font-medium tracking-[-0.04em] text-zinc-950"
                >
                  Column mapping
                </h2>
                <p className="mt-3 text-sm leading-6 text-zinc-500">
                  Each column of your file feeds the Vestry field above it. Change a pill to remap.
                </p>
              </div>

              {/* overflow-x creates a scrollport that also clips Y; pad so pill borders stay visible. */}
              <div className="w-full max-w-[min(100%,1200px)] overflow-x-auto px-1 pb-2 pt-2">
                <div className="mx-auto w-max">
                  <div className="grid gap-x-4" style={mappingGridStyle}>
                    {mappingColumns.map((header) => {
                      const assigned = assignmentByHeader.get(header)
                      return (
                        <div key={`field-${header}`} className="flex justify-center">
                          <span className="relative inline-flex">
                            <select
                              aria-label={`Vestry field for ${header}`}
                              value={assigned ?? ''}
                              disabled={pending}
                              onChange={(event) => {
                                const nextField = event.target.value as CsvImportCanonicalField | ''
                                if (nextField) onMappingChange(nextField, header)
                              }}
                              className={cn(
                                'h-7 max-w-full appearance-none truncate rounded-full bg-white pl-3 pr-8 text-xs font-medium outline-none transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:ring-zinc-200 disabled:opacity-50',
                                assigned
                                  ? 'border-[0.5px] border-black/[0.12] text-zinc-800'
                                  : 'border border-dashed border-zinc-300 text-zinc-400 hover:border-zinc-400'
                              )}
                              style={{ maxWidth: mappingColumnWidth - 8 }}
                            >
                              {!assigned ? <option value="">Not imported</option> : null}
                              {assignableFields.map((field) => (
                                <option key={field} value={field}>
                                  {FIELD_LABELS[field]}
                                </option>
                              ))}
                            </select>
                            <HugeiconsIcon
                              icon={ArrowDown01Icon}
                              size={12}
                              strokeWidth={1.7}
                              className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-400"
                              aria-hidden
                            />
                          </span>
                        </div>
                      )
                    })}
                    {mappingColumns.map((header) => {
                      const assigned = assignmentByHeader.get(header)
                      return (
                        <div
                          key={`connector-${header}`}
                          aria-hidden
                          className="flex justify-center pb-1 pt-2"
                        >
                          <span
                            className={cn('h-6 w-px', assigned ? 'bg-zinc-300' : 'bg-zinc-100')}
                          />
                        </div>
                      )
                    })}
                  </div>
                  <div className="relative mt-1">
                    <div
                      className="grid gap-x-4 border-b border-zinc-200 pb-2"
                      style={mappingGridStyle}
                    >
                      {mappingColumns.map((header) => (
                        <div
                          key={`header-${header}`}
                          className="truncate px-1.5 text-xs font-medium text-zinc-700"
                          title={header}
                        >
                          {header}
                        </div>
                      ))}
                    </div>
                    <div className="relative grid gap-x-4" style={mappingGridStyle}>
                      {previewRows.slice(0, 5).map((row, rowIndex) =>
                        mappingColumns.map((header) => (
                          <div
                            // biome-ignore lint/suspicious/noArrayIndexKey: preview rows are positional file excerpts.
                            key={`cell-${rowIndex}-${header}`}
                            className="truncate px-1.5 py-2 text-xs tabular-nums text-zinc-600"
                            title={row[header] ?? undefined}
                          >
                            {row[header]?.trim() ? row[header] : '—'}
                          </div>
                        ))
                      )}
                      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-white to-transparent" />
                    </div>
                  </div>
                  {previewRows.length === 0 ? (
                    <p className="mt-3 text-center text-xs text-zinc-400">
                      File preview is unavailable until the first analysis finishes.
                    </p>
                  ) : null}
                </div>
              </div>
            </section>
          ) : (
            <div className="flex flex-1 items-center justify-center px-6 py-16">
              <p className="max-w-sm text-center text-sm leading-6 text-zinc-500">
                Column mapping appears here after the first analysis finishes.
              </p>
            </div>
          )}
        </div>
      </div>

      <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-zinc-100 px-6 py-3 lg:px-8">
        {!required ? (
          <Button type="button" variant="outline" size="sm" disabled={pending} onClick={onCancel}>
            Back to row review
          </Button>
        ) : null}
        <Button type="button" size="sm" disabled={!canSubmit || pending} onClick={onSubmit}>
          {pending ? 'Reanalyzing…' : 'Save mapping and reanalyze'}
        </Button>
      </footer>
    </div>
  )
}

function ConfirmSurface({
  session,
  canApprove,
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
  canApprove: boolean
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
  const remainingCount = pendingTransactionCount(session)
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
  const committedCount = session.counts.committed ?? 0
  const decisionStats =
    committedCount > 0
      ? [
          ['Remaining', remainingCount],
          ['Already imported', committedCount],
          ['Excluded', session.counts.excluded],
          ['Exceptions', session.counts.exceptions],
        ]
      : [
          ['Included', session.counts.included],
          ['Excluded', session.counts.excluded],
          ['Duplicates', session.counts.duplicates],
          ['Exceptions', session.counts.exceptions],
        ]

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6 lg:px-8">
        <div data-testid="csv-confirm-card" className="max-w-4xl">
          <section className="border-b border-zinc-100 pb-5" aria-label="Import facts">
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
          <dl className="flex flex-wrap items-start gap-8 border-b border-zinc-100 py-5">
            {decisionStats.map(([label, value]) => (
              <div key={label}>
                <dt className="text-[10px] text-zinc-500">{label}</dt>
                <dd className="mt-0.5 text-lg font-medium tabular-nums text-zinc-950">
                  {Number(value).toLocaleString()}
                </dd>
              </div>
            ))}
          </dl>
          <section className="py-5" aria-labelledby="csv-confirm-preview-title">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div>
                <h3 id="csv-confirm-preview-title" className="text-xs font-medium text-zinc-900">
                  Included transaction preview
                </h3>
                <p className="mt-1 text-[10px] tabular-nums text-zinc-500">
                  First {Math.min(preview?.total ?? remainingCount, 10).toLocaleString()} of{' '}
                  {remainingCount.toLocaleString()} remaining rows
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
                              ? `${entityName(row.account)} ↔ ${entityName(row.counter_account)}`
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
                            ) : row.amount !== null && row.amount !== undefined && row.currency ? (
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
                  <p className="px-2 py-4 text-xs text-zinc-500">No included rows were returned.</p>
                ) : null}
              </div>
            )}
          </section>
          {error ? (
            <p role="alert" className="border-t border-zinc-100 py-4 text-xs text-red-600">
              {error}
            </p>
          ) : null}
        </div>
      </div>
      <footer className="flex shrink-0 items-center justify-end gap-2 border-t border-zinc-100 bg-white px-6 py-3 lg:px-8">
        <Button type="button" variant="outline" size="sm" disabled={pending} onClick={onBack}>
          Back to review
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={!canApprove || pending || !previewReady}
          onClick={onApprove}
        >
          {pending ? 'Submitting…' : `Import ${transactionLabel(remainingCount)}`}
        </Button>
      </footer>
    </div>
  )
}

function ReviewApprovePill({
  session,
  canApprove,
  pendingCount,
  actionDisabled,
  onContinue,
}: {
  session: CsvImportSession
  canApprove: boolean
  pendingCount: number
  actionDisabled: boolean
  onContinue: () => void
}) {
  const remainingCount = pendingTransactionCount(session)
  return (
    <div
      className="absolute bottom-6 right-6 z-40 flex items-center gap-1 rounded-full bg-white/95 p-1.5 pl-1.5 shadow-[0_1px_2px_rgba(0,0,0,0.06),0_10px_30px_-12px_rgba(0,0,0,0.22)] backdrop-blur-xl"
      data-csv-approve-pill
    >
      <p className="mr-1 flex items-center gap-1.5 whitespace-nowrap px-1.5 text-[12px] font-medium tabular-nums text-zinc-700">
        {canApprove ? (
          <>
            <span
              className="inline-flex size-4 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-white"
              aria-hidden
            >
              <HugeiconsIcon icon={Tick02Icon} size={11} strokeWidth={2.5} />
            </span>
            {remainingCount.toLocaleString()} ready to import
          </>
        ) : pendingCount > 0 ? (
          <>
            <HugeiconsIcon
              icon={AlertCircleIcon}
              size={13}
              strokeWidth={1.8}
              className="shrink-0 text-amber-500"
              aria-hidden
            />
            {pendingCount.toLocaleString()} to review
          </>
        ) : remainingCount <= 0 ? (
          'No rows included yet'
        ) : (
          <>
            <span className="size-1.5 rounded-full bg-amber-500" aria-hidden />
            Finish setup to import
          </>
        )}
      </p>
      <Button
        type="button"
        size="sm"
        disabled={!canApprove || actionDisabled}
        onClick={onContinue}
        className="h-7 rounded-full px-2.5 text-[12px]"
      >
        Confirm & import
        <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
      </Button>
    </div>
  )
}

function CommittingSurface({
  session,
  handoffPending,
  reduceMotion,
}: {
  session: CsvImportSession
  handoffPending: boolean
  reduceMotion: boolean
}) {
  const completed = Math.max(0, session.progress?.completed ?? 0)
  const fallbackTotal = pendingTransactionCount(session) || session.counts.importable || 1
  const total = Math.max(1, session.progress?.total ?? fallbackTotal)
  const percent = Math.min(
    100,
    Math.max(
      0,
      typeof session.progress?.percent === 'number'
        ? session.progress.percent
        : (completed / total) * 100
    )
  )
  const valueText = handoffPending
    ? 'Starting background import'
    : `${completed.toLocaleString()} of ${total.toLocaleString()} imported`

  return (
    <div className="flex min-h-0 flex-1 items-center justify-center px-6 py-12 text-center">
      <div className="w-full max-w-md">
        <p className="text-[13px] font-medium text-zinc-800">
          {handoffPending ? 'Starting import…' : 'Importing to ledger'}
        </p>
        <p className="mt-1 text-[12px] tabular-nums text-zinc-500" aria-live="polite" aria-atomic>
          {valueText}
        </p>
        <div
          className="mx-auto mt-5 h-1.5 w-full overflow-hidden rounded-full bg-zinc-100"
          role="progressbar"
          aria-label="Background import progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(percent)}
          aria-valuetext={valueText}
        >
          <motion.div
            className="h-full rounded-full bg-[#504B04]"
            initial={false}
            animate={{ width: `${percent}%` }}
            transition={{ duration: reduceMotion ? 0 : 0.28, ease: [0.2, 0, 0, 1] }}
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
      <div className="mx-auto flex min-h-full w-full max-w-4xl flex-col justify-center">
      <motion.div
        initial={{ opacity: 0, scale: reduceMotion ? 1 : 0.98 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: reduceMotion ? 0 : 0.2, ease: [0.2, 0, 0, 1] }}
        className="w-full"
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
        <div className="mt-6 grid grid-cols-2 gap-3">
          {(
            [
              ['Excluded', session.counts.excluded],
              ['Duplicates', session.counts.duplicates],
            ] as const
          ).map(([label, count]) => (
            <MetricCard
              key={label}
              label={label}
              headerClassName="h-auto px-4 pt-3.5"
              contentClassName="px-4 pb-3.5 pt-2.5"
            >
              <p className="text-[22px] font-light leading-none tabular-nums tracking-tight text-zinc-950">
                {count.toLocaleString()}
              </p>
            </MetricCard>
          ))}
        </div>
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
    </div>
  )
}

export function CsvImportReviewWorkspace({
  session,
  onSessionChange,
  pageSize = DEFAULT_PAGE_SIZE,
  setupOpen,
  onSetupOpenChange,
}: CsvImportReviewWorkspaceProps) {
  const reduceMotion = Boolean(useReducedMotion())
  const queryClient = useQueryClient()
  const ledgerAccountsState = useLedgerAccounts()
  type RowFilter = 'to_review' | 'all' | 'include' | 'exclude'
  type TransactionTypeFilter = Extract<CsvImportRowTransactionType, 'expense' | 'income'>
  const initialRowFilter: RowFilter =
    session.status === 'needs_input' || (session.counts.to_review ?? 0) > 0 ? 'to_review' : 'all'
  const [data, setData] = useState<CsvImportRowsResponse | null>(null)
  const [initialLoading, setInitialLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [page, setPage] = useState(1)
  const [rowFilter, setRowFilter] = useState<RowFilter>(initialRowFilter)
  const [transactionTypeFilter, setTransactionTypeFilter] = useState<TransactionTypeFilter | null>(
    null
  )
  const [resolutionFilter, setResolutionFilter] = useState<CsvImportResolutionFilter | null>(null)
  const [recurringOnly, setRecurringOnly] = useState(false)
  /**
   * Sidebar selection is first-class state, not derived from the filtered queue.
   * Queue membership can change after include/exclude *or* issue resolution
   * (category/currency/settlement/duplicate, …) — and session.status may flip
   * needs_input ↔ ready. The open transaction stays until the user activates
   * another row or a new import session id mounts.
   */
  const [activeRow, setActiveRow] = useState<CsvImportRow | null>(null)
  const activeRowRef = useRef<CsvImportRow | null>(null)
  const [detailSidebarOpen, setDetailSidebarOpen] = useState(false)
  const [checkedRowIds, setCheckedRowIds] = useState<Set<string>>(() => new Set())
  /**
   * Snapshots of checked rows so they can stay in the queue after a filter
   * refresh drops them (e.g. Unprocessed → Resolved after Intelligence Resolve).
   * Cleared only when the user deselects / clears the bulk pill.
   */
  const [retainedSelectedRows, setRetainedSelectedRows] = useState(
    () => new Map<string, CsvImportRow>()
  )
  const dataRef = useRef<CsvImportRowsResponse | null>(null)
  const retainedSelectedRowsRef = useRef(retainedSelectedRows)
  const checkedRowIdsRef = useRef(checkedRowIds)
  const activateRow = useCallback((rowId: string) => {
    const fromQueue =
      dataRef.current?.items.find((row) => row.id === rowId) ??
      retainedSelectedRowsRef.current.get(rowId)
    if (fromQueue) setActiveRow(fromQueue)
    setDetailSidebarOpen(true)
  }, [])
  const [requestedBulkView, setRequestedBulkView] = useState<'account' | 'category' | null>(null)
  const [currentVersion, setCurrentVersion] = useState(session.version)
  const [pendingRowId, setPendingRowId] = useState<string | null>(null)
  const [bulkPending, setBulkPending] = useState(false)
  const [resolutionRun, setResolutionRun] = useState<CsvReviewResolutionRun | null>(null)
  const [resolverPending, setResolverPending] = useState(false)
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
  const [localSetupOpen, setLocalSetupOpen] = useState(false)
  const [setupPending, setSetupPending] = useState(false)
  const [entityConfirmPending, setEntityConfirmPending] = useState(false)
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>(
    () => session.mapping?.answers ?? {}
  )
  const [mappingEdits, setMappingEdits] = useState<
    Partial<Record<CsvImportCanonicalField, string>>
  >({})
  const hasLoadedRowsRef = useRef(false)
  /** Post-mutation reconcile refetch: keep current UI painted (no dim / "Updating…"). */
  const silentRowsRefreshRef = useRef(false)
  /** Include/exclude is optimistic — avoid pendingRowId so the sidebar does not opacity-flash. */
  const decisionInFlightRef = useRef(false)

  const requestRowsRefresh = useCallback((options?: { silent?: boolean }) => {
    silentRowsRefreshRef.current = Boolean(options?.silent)
    setRowsRefreshNonce((current) => current + 1)
  }, [])

  useEffect(() => {
    dataRef.current = data
  }, [data])

  useEffect(() => {
    activeRowRef.current = activeRow
  }, [activeRow])

  useEffect(() => {
    retainedSelectedRowsRef.current = retainedSelectedRows
  }, [retainedSelectedRows])

  useEffect(() => {
    checkedRowIdsRef.current = checkedRowIds
  }, [checkedRowIds])

  // Keep a local snapshot of every checked row so silent filter refreshes
  // (resolve → leave Unprocessed) do not yank them out of the bulk selection UX.
  useEffect(() => {
    setRetainedSelectedRows((prev) => {
      const next = new Map<string, CsvImportRow>()
      for (const id of checkedRowIds) {
        const fromData = data?.items.find((row) => row.id === id)
        const fromPrev = prev.get(id)
        if (fromData) next.set(id, fromData)
        else if (fromPrev) next.set(id, fromPrev)
      }
      if (
        next.size === prev.size &&
        [...next].every(([id, row]) => prev.get(id) === row)
      ) {
        return prev
      }
      return next
    })
  }, [checkedRowIds, data?.items])

  // Fallback: checked ids with no cached body (rare) — hydrate by identity.
  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) return
    const missing = [...checkedRowIds].filter(
      (id) =>
        !retainedSelectedRows.has(id) && !(data?.items.some((row) => row.id === id) ?? false)
    )
    if (missing.length === 0) return
    const controller = new AbortController()
    void Promise.all(
      missing.map((id) => getCsvImportRow(session.id, id, controller.signal))
    )
      .then((rows) => {
        if (controller.signal.aborted) return
        setRetainedSelectedRows((prev) => {
          const next = new Map(prev)
          let changed = false
          for (const row of rows) {
            if (!checkedRowIdsRef.current.has(row.id)) continue
            next.set(row.id, row)
            changed = true
          }
          return changed ? next : prev
        })
      })
      .catch(() => undefined)
    return () => controller.abort()
  }, [checkedRowIds, data?.items, retainedSelectedRows, session.id, session.status])

  useEffect(() => {
    if (requestError) toast.error(requestError)
  }, [requestError])

  /** Patch the filtered queue and the open sidebar row (when it is the target). */
  const patchLoadedRow = useCallback(
    (rowId: string, patch: (row: CsvImportRow) => CsvImportRow) => {
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) => (row.id === rowId ? patch(row) : row)),
            }
          : current
      )
      setActiveRow((current) => (current?.id === rowId ? patch(current) : current))
    },
    []
  )
  const patchResolutionRows = useCallback((run: CsvReviewResolutionRun) => {
    const patch = (row: CsvImportRow): CsvImportRow => {
      if (!run.selected_row_ids.includes(row.id)) return row
      const status =
        run.status === 'failed'
          ? 'failed'
          : (run.row_statuses[row.id] as CsvImportRow['ai_resolution_status'])
      return {
        ...row,
        ai_resolution_status: status ?? run.status,
        suggestions: run.items.filter(
          (item) => item.row_id === row.id && item.status === 'resolved'
        ),
      }
    }
    setData((current) =>
      current ? { ...current, items: current.items.map((row) => patch(row)) } : current
    )
    setActiveRow((current) => (current ? patch(current) : current))
    setRetainedSelectedRows((prev) => {
      const next = new Map(prev)
      let changed = false
      for (const id of run.selected_row_ids) {
        const base =
          next.get(id) ?? dataRef.current?.items.find((row) => row.id === id) ?? null
        if (!base) continue
        const patched = patch(base)
        if (next.get(id) !== patched) {
          next.set(id, patched)
          changed = true
        }
      }
      return changed ? next : prev
    })
  }, [])
  const approvalKeysRef = useRef(new Map<string, string>())
  const committedProposalRefreshesRef = useRef(new Set<string>())
  const onSessionChangeRef = useRef(onSessionChange)
  const onSetupOpenChangeRef = useRef(onSetupOpenChange)
  const queueButtonRefs = useRef(new Map<string, HTMLButtonElement>())
  // Keep the setter identity stable across controlled open toggles. Session-reset
  // effects depend on setShowSetup; if it changes when setupOpen flips, they
  // immediately force setup closed again (ready sessions → 0.1s File setup flicker).
  const setupControlled = setupOpen !== undefined
  const showSetup = setupControlled ? Boolean(setupOpen) : localSetupOpen
  const setShowSetup = useCallback(
    (open: boolean) => {
      if (!setupControlled) setLocalSetupOpen(open)
      onSetupOpenChangeRef.current?.(open)
    },
    [setupControlled]
  )

  const actionableQuestions = useMemo(
    () => (session.questions ?? []).filter((question) => question.id !== 'rows'),
    [session.questions]
  )
  const proposedAccountOptions = useMemo(
    () => proposalAssignmentOptions(session.account_matches ?? []),
    [session.account_matches]
  )
  const proposedCategoryOptions = useMemo(
    () => proposalAssignmentOptions(session.category_matches ?? []),
    [session.category_matches]
  )
  const categoriesQuery = useCategories()
  const setupRequired = session.status === 'needs_input' && actionableQuestions.length > 0
  const accountsConfirmed = Boolean(session.entity_setup?.accounts_confirmed_at)
  const categoriesConfirmed = Boolean(session.entity_setup?.categories_confirmed_at)
  const selectedRow = activeRow
  const selectedRowId = activeRow?.id ?? null
  const detailCategoryOptions = useMemo(() => {
    const items = categoriesQuery.data?.items ?? []
    const type = selectedRow?.transaction_type
    if (type !== 'expense' && type !== 'income') return items
    return items.filter((category) => {
      if (String(category.type).trim().toLowerCase() !== type) return false
      return type !== 'expense' || category.is_budgetable !== false
    })
  }, [categoriesQuery.data?.items, selectedRow?.transaction_type])
  const totalPages = Math.max(1, data?.pages ?? 1)
  const pendingCount =
    rowFilter === 'to_review' && data
      ? data.total
      : typeof session.counts.to_review === 'number'
        ? Math.max(0, session.counts.to_review)
        : Math.max(0, session.counts.total - session.counts.included - session.counts.excluded)
  const canApprove =
    session.status === 'ready' &&
    pendingTransactionCount(session) > 0 &&
    accountsConfirmed &&
    categoriesConfirmed &&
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
  const resolverWorking =
    resolverPending || resolutionRun?.status === 'queued' || resolutionRun?.status === 'working'
  const requestedResolutionMatchesSelection = Boolean(
    resolutionRun &&
      resolutionRun.selected_row_ids.length === checkedRowIds.size &&
      resolutionRun.selected_row_ids.every((rowId) => checkedRowIds.has(rowId))
  )
  const resolvedRunRowIds = new Set(
    resolutionRun?.items
      .filter((item) => item.status === 'resolved')
      .map((item) => item.row_id) ?? []
  )
  const resolvedResolutionMatchesSelection = Boolean(
    resolutionRun?.status === 'ready' &&
      resolvedRunRowIds.size > 0 &&
      resolvedRunRowIds.size === checkedRowIds.size &&
      [...resolvedRunRowIds].every((rowId) => checkedRowIds.has(rowId))
  )
  const resolutionMatchesSelection =
    requestedResolutionMatchesSelection || resolvedResolutionMatchesSelection
  const selectedResolutionRun = resolutionMatchesSelection ? resolutionRun : null
  const selectedRows = useMemo(() => {
    const byId = new Map<string, CsvImportRow>()
    for (const row of data?.items ?? []) {
      if (checkedRowIds.has(row.id)) byId.set(row.id, row)
    }
    for (const [id, row] of retainedSelectedRows) {
      if (checkedRowIds.has(id) && !byId.has(id)) byId.set(id, row)
    }
    return [...checkedRowIds]
      .map((id) => byId.get(id))
      .filter((row): row is CsvImportRow => Boolean(row))
  }, [checkedRowIds, data?.items, retainedSelectedRows])

  const queueData = useMemo(() => {
    if (!data) return null
    const serverIds = new Set(data.items.map((row) => row.id))
    const orphans = [...checkedRowIds]
      .filter((id) => !serverIds.has(id))
      .map((id) => retainedSelectedRows.get(id))
      .filter((row): row is CsvImportRow => Boolean(row))
      .sort((a, b) => a.row_number - b.row_number)
    if (orphans.length === 0) return data
    return { ...data, items: [...orphans, ...data.items] }
  }, [checkedRowIds, data, retainedSelectedRows])

  const dimmedRowIds = useMemo(() => {
    if (!data) return new Set<string>()
    const serverIds = new Set(data.items.map((row) => row.id))
    return new Set([...checkedRowIds].filter((id) => !serverIds.has(id)))
  }, [checkedRowIds, data])
  // A resolution run may leave one selection split between ready rows and
  // rows that still need the user. The accept endpoint is intentionally
  // atomic for its payload, so submit only rows with actionable ready fixes.
  const selectedReadyResolutions = useMemo(() => {
    const suggestionIdsByRow = new Map<string, Set<string>>()
    const addSuggestion = (rowId: string, suggestionId: string) => {
      if (!checkedRowIds.has(rowId)) return
      const suggestionIds = suggestionIdsByRow.get(rowId) ?? new Set<string>()
      suggestionIds.add(suggestionId)
      suggestionIdsByRow.set(rowId, suggestionIds)
    }

    for (const row of selectedRows) {
      if (row.ai_resolution_status !== 'ready') continue
      for (const item of row.suggestions ?? []) {
        if (item.status === 'resolved') addSuggestion(row.id, item.id)
      }
    }
    if (selectedResolutionRun?.status === 'ready') {
      for (const item of selectedResolutionRun.items) {
        if (
          item.status === 'resolved' &&
          selectedResolutionRun.row_statuses[item.row_id] === 'ready'
        ) {
          addSuggestion(item.row_id, item.id)
        }
      }
    }

    return {
      rowIds: [...checkedRowIds].filter((rowId) => suggestionIdsByRow.has(rowId)),
      suggestionCount: [...suggestionIdsByRow.values()].reduce(
        (count, suggestionIds) => count + suggestionIds.size,
        0
      ),
    }
  }, [checkedRowIds, selectedResolutionRun, selectedRows])
  const bulkResolverStatus =
    selectedReadyResolutions.rowIds.length > 0 ? 'ready' : selectedResolutionRun?.status ?? null
  const resolvedSuggestionCount = selectedReadyResolutions.suggestionCount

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

  const previewRows = useMemo(
    () => (data?.items ?? []).slice(0, 5).map((row) => row.raw ?? {}),
    [data?.items]
  )

  useEffect(() => {
    onSessionChangeRef.current = onSessionChange
  }, [onSessionChange])

  useEffect(() => {
    onSetupOpenChangeRef.current = onSetupOpenChange
  }, [onSetupOpenChange])

  // Hard reset only when the import session identity changes. Resolving the
  // last to-review issue flips needs_input → ready via onSessionChange; that
  // must NOT clear activeRow or the sticky sidebar unmounts mid-edit.
  useEffect(() => {
    setData(null)
    hasLoadedRowsRef.current = false
    setPage(1)
    setRowFilter(
      session.status === 'needs_input' || (session.counts.to_review ?? 0) > 0 ? 'to_review' : 'all'
    )
    setTransactionTypeFilter(null)
    setResolutionFilter(null)
    setRecurringOnly(false)
    setActiveRow(null)
    setDetailSidebarOpen(false)
    setCheckedRowIds(new Set())
    setResolutionRun(null)
    setResolverPending(false)
    setSurface('review')
    setConfirmPreview(null)
    setConfirmPreviewError(null)
    setShowSetup(session.status === 'needs_input' && actionableQuestions.length > 0)
    setApprovalSubmitted(false)
    setRequestError(null)
    setRequestNotice(null)
    setProposalGroups([])
    setProposalPendingGroupId(null)
    setProposalLoading(false)
    setProposalError(null)
    // session.status / questions are read for the *initial* filter only.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- session.id is the reset key
  }, [session.id, setShowSetup])

  // Soft status transitions inside the review surface (needs_input ↔ ready).
  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) {
      setActiveRow(null)
      setData(null)
      hasLoadedRowsRef.current = false
      setDetailSidebarOpen(false)
      return
    }
    setShowSetup(session.status === 'needs_input' && actionableQuestions.length > 0)
  }, [actionableQuestions.length, session.status, setShowSetup])

  useEffect(() => {
    setCurrentVersion(session.version)
  }, [session.version])

  useEffect(() => {
    setQuestionAnswers(session.mapping?.answers ?? {})
    setMappingEdits({})
    if (session.status === 'needs_input' && actionableQuestions.length > 0) setShowSetup(true)
  }, [
    actionableQuestions.length,
    session.mapping?.answers,
    session.status,
    session.version,
    setShowSetup,
  ])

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
    if (!resolutionRun || !['queued', 'working'].includes(resolutionRun.status)) return
    const controller = new AbortController()
    let polling = false
    const poll = () => {
      if (polling) return
      polling = true
      getCsvReviewResolution(session.id, resolutionRun.id, controller.signal)
        .then((latest) => {
          if (controller.signal.aborted) return
          setResolutionRun(latest)
          patchResolutionRows(latest)
          if (latest.status === 'ready') {
            const count = latest.items.filter((item) => item.status === 'resolved').length
            setActionAnnouncement(
              count > 0
                ? `AI resolved ${count.toLocaleString()} review ${count === 1 ? 'item' : 'items'}. Review or accept the fixes.`
                : 'AI found no safe fixes in the selected rows.'
            )
            if (count === 0) {
              setCheckedRowIds(new Set())
            }
            requestRowsRefresh({ silent: true })
          } else if (latest.status === 'failed') {
            setRequestError(latest.error || 'AI could not resolve the selected reviews')
            setCheckedRowIds(new Set())
          }
        })
        .catch((error: unknown) => {
          if (!controller.signal.aborted) {
            setRequestError(error instanceof Error ? error.message : 'Unable to check AI progress')
          }
        })
        .finally(() => {
          polling = false
        })
    }
    poll()
    const timer = window.setInterval(poll, 1000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [patchResolutionRows, requestRowsRefresh, resolutionRun, session.id])

  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) return
    const controller = new AbortController()
    const firstLoad = !hasLoadedRowsRef.current
    const silentRefresh = silentRowsRefreshRef.current
    silentRowsRefreshRef.current = false
    if (firstLoad) setInitialLoading(true)
    else if (!silentRefresh) setRefreshing(true)
    setRequestError(null)

    getCsvImportRows(
      session.id,
      {
        page,
        page_size: pageSize,
        ...(rowFilter === 'to_review'
          ? { attention: 'incomplete' as const }
          : rowFilter === 'all'
            ? {}
            : { decision: rowFilter }),
        ...(transactionTypeFilter ? { transaction_type: transactionTypeFilter } : {}),
        ...(resolutionFilter ? { resolution_status: resolutionFilter } : {}),
        ...(recurringOnly ? { recurring_only: true } : {}),
      },
      controller.signal
    )
      .then((response) => {
        hasLoadedRowsRef.current = true
        setData(response)
        // Refresh may drop the open row from the filtered queue — keep it
        // pinned so the sidebar stays mounted across include/exclude *and*
        // issue-resolution (category/currency/settlement/duplicate, …).
        const current = activeRowRef.current
        if (current) {
          const refreshed = response.items.find((row) => row.id === current.id)
          if (refreshed) {
            setActiveRow(refreshed)
          } else {
            // A successful fix removes the selected row from an incomplete
            // queue. Fetch it by identity so the pinned detail uses the
            // server's reconciled issues/readiness instead of a stale snapshot.
            getCsvImportRow(session.id, current.id, controller.signal)
              .then((row) => {
                if (!controller.signal.aborted && activeRowRef.current?.id === row.id) {
                  setActiveRow(row)
                }
              })
              .catch((error: unknown) => {
                if (!controller.signal.aborted) {
                  setRequestError(
                    error instanceof Error ? error.message : 'The edited row could not be refreshed'
                  )
                }
              })
          }
        }
        // Issue fixes can shrink the filtered total; clamp without dimming.
        if (response.pages >= 1 && page > response.pages) {
          silentRowsRefreshRef.current = true
          setPage(response.pages)
        }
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
  }, [
    rowFilter,
    transactionTypeFilter,
    resolutionFilter,
    recurringOnly,
    page,
    pageSize,
    rowsRefreshNonce,
    session.id,
    session.status,
  ])

  useEffect(() => {
    if (surface !== 'confirm' || session.status !== 'ready') return
    const controller = new AbortController()
    setConfirmPreview(null)
    setConfirmPreviewLoading(true)
    setConfirmPreviewError(null)
    getCsvImportRows(
      session.id,
      { page: 1, page_size: 10, decision: 'include', pending_only: true },
      controller.signal
    )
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
  }, [confirmPreviewNonce, session.id, session.status, session.version, surface])

  const synchronizeAfterConflict = async (error: unknown): Promise<boolean> => {
    if (csvImportConflictVersion(error) === null) return false
    try {
      const latest = await getCsvImport(session.id)
      setCurrentVersion(latest.version)
      setSurface('review')
      setConfirmPreview(null)
      setConfirmPreviewError(null)
      setApprovalSubmitted(latest.status !== 'ready')
      requestRowsRefresh()
      setRequestError(null)
      setRequestNotice('This import changed elsewhere. The latest version is now loaded.')
      setActionAnnouncement('Latest CSV import version loaded.')
      onSessionChange(latest)
    } catch {
      setRequestError('This import changed elsewhere. Reload it before trying again.')
    }
    return true
  }

  const runBulkMutation = async (
    mutation: (version: number) => Promise<CsvImportSession>
  ): Promise<CsvImportSession> => {
    try {
      return await mutation(currentVersion)
    } catch (error: unknown) {
      const authoritativeVersion = csvImportConflictVersion(error)
      if (authoritativeVersion === null) throw error
      return mutation(authoritativeVersion)
    }
  }

  const handleDecision = async (nextDecision: 'include' | 'exclude') => {
    if (!activeRow || decisionInFlightRef.current || pendingRowId || refreshing) return
    if (activeRow.decision === nextDecision) return
    const row = activeRow
    const previousDecision = row.decision
    const currentData = data
    const updatedRow = { ...row, decision: nextDecision }
    const versionAtSubmit = currentVersion

    // Optimistic UI first: never set pendingRowId here — that disables every
    // sidebar control with opacity-40 and reads as a full-panel flash.
    decisionInFlightRef.current = true
    setActiveRow(updatedRow)
    setDetailSidebarOpen(true)
    setRequestError(null)
    setRequestNotice(null)

    if (currentData) {
      const inQueue = currentData.items.some((item) => item.id === row.id)
      const staysInFilter =
        rowFilter === 'all' ||
        rowFilter === nextDecision ||
        (rowFilter === 'to_review' && nextDecision !== 'exclude')
      const items = staysInFilter
        ? inQueue
          ? currentData.items.map((item) => (item.id === row.id ? updatedRow : item))
          : currentData.items
        : currentData.items.filter((item) => item.id !== row.id)
      const removed = !staysInFilter && inQueue ? 1 : 0
      const nextTotal = Math.max(0, currentData.total - removed)
      const nextPages = Math.max(1, Math.ceil(nextTotal / pageSize))
      setData({
        ...currentData,
        page: Math.min(currentData.page, nextPages),
        items,
        total: nextTotal,
        pages: nextPages,
      })
      if (page > nextPages) {
        // Page clamp must not flash "Updating rows…" over the open sidebar.
        silentRowsRefreshRef.current = true
        setPage(nextPages)
      }
    }

    try {
      const updatedSession = await updateCsvImportRowDecisions(session.id, {
        version: versionAtSubmit,
        decisions: [{ row_id: row.id, decision: nextDecision }],
      })
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)
      setActionAnnouncement(
        `Row ${row.row_number} ${nextDecision === 'include' ? 'included' : 'excluded'}.`
      )
    } catch (error: unknown) {
      setActiveRow({ ...row, decision: previousDecision })
      requestRowsRefresh({ silent: true })
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to update this row')
      }
    } finally {
      decisionInFlightRef.current = false
    }
  }

  const handleDescriptionUpdate = async (rowId: string, description: string): Promise<boolean> => {
    if (pendingRowId || refreshing || !data) return false
    const row =
      data.items.find((item) => item.id === rowId) ?? (activeRow?.id === rowId ? activeRow : null)
    if (!row) return false
    setPendingRowId(rowId)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await updateCsvImportRow(session.id, rowId, {
        version: currentVersion,
        description,
      })
      setCurrentVersion(updatedSession.version)
      patchLoadedRow(rowId, (item) => ({ ...item, description }))
      onSessionChange(updatedSession)
      setActionAnnouncement(`Row ${row.row_number} description updated.`)
      return true
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(
          error instanceof Error ? error.message : 'Unable to update this description'
        )
      }
      return false
    } finally {
      setPendingRowId(null)
    }
  }

  const handleCurrencyUpdate = async (rowId: string, currency: string) => {
    if (pendingRowId || refreshing || !data) return
    setPendingRowId(rowId)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await updateCsvImportRowCurrency(session.id, rowId, {
        version: currentVersion,
        currency,
      })
      setCurrentVersion(updatedSession.version)
      // Patch the edited value for immediate feedback; issues and readiness
      // are server-derived, so silently refetch the reconciled row state.
      // Currency edits can also clear amount-precision issues ("adjust the
      // amount or currency"); reconcile re-adds any that still apply.
      patchLoadedRow(rowId, (row) =>
        withoutFieldIssues(withoutFieldIssues({ ...row, currency }, 'currency'), 'amount')
      )
      setDetailSidebarOpen(true)
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement(`Row currency set to ${currency}.`)
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to update row currency')
      }
    } finally {
      setPendingRowId(null)
    }
  }

  const handleSettlementUpdate = async (
    rowId: string,
    settledAmount: number,
    settledCurrency: string
  ) => {
    if (pendingRowId || refreshing || !data) return
    setRequestError(null)
    setRequestNotice(null)
    // Optimistic first — Prefill ✓ must instantly become a solid filled pill
    // and drop settlement_confirmation_required from Review (field alias is
    // "settlement", not "settled_amount").
    patchLoadedRow(rowId, (row) =>
      withoutFieldIssues(
        {
          ...row,
          settled_amount: settledAmount,
          settled_currency: settledCurrency,
        },
        'settlement'
      )
    )
    setDetailSidebarOpen(true)
    setPendingRowId(rowId)
    try {
      const updatedSession = await updateCsvImportRowSettlement(session.id, rowId, {
        version: currentVersion,
        settled_amount: settledAmount,
        settled_currency: settledCurrency,
      })
      setCurrentVersion(updatedSession.version)
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement(`Row received amount updated in ${settledCurrency}.`)
    } catch (error: unknown) {
      requestRowsRefresh({ silent: true })
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to update received amount')
      }
    } finally {
      setPendingRowId(null)
    }
  }

  const handleTransactionTypeUpdate = async (
    rowId: string,
    transactionType: CsvImportRowTransactionType
  ) => {
    if (pendingRowId || refreshing || !data) return
    setPendingRowId(rowId)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await updateCsvImportRow(session.id, rowId, {
        version: currentVersion,
        transaction_type: transactionType,
      })
      setCurrentVersion(updatedSession.version)
      // Patch the edited value for immediate feedback; issues and readiness
      // are server-derived, so silently refetch the reconciled row state.
      patchLoadedRow(rowId, (row) =>
        withoutFieldIssues({ ...row, transaction_type: transactionType }, 'direction')
      )
      setDetailSidebarOpen(true)
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement(`Row transaction type set to ${transactionType}.`)
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(
          error instanceof Error ? error.message : 'Unable to update transaction type'
        )
      }
    } finally {
      setPendingRowId(null)
    }
  }

  const applyDuplicateDecisionToRows = async (
    rowIds: string[],
    decision: Exclude<CsvImportDuplicateDecision, 'none'>,
    matchTransactionId?: string | null
  ): Promise<boolean> => {
    if (rowIds.length === 0 || bulkPending || pendingRowId || refreshing || !data) return false
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await runBulkMutation((version) =>
        updateCsvImportDuplicateDecisions(session.id, {
          version,
          row_ids: rowIds,
          decision,
          ...(matchTransactionId ? { match_transaction_id: matchTransactionId } : {}),
        })
      )
      const targetIds = new Set(rowIds)
      // Patch match + rollup decision for immediate feedback; readiness/counts
      // and the confirmed-duplicate exclude transition are server-derived.
      const patchDuplicate = (row: CsvImportRow): CsvImportRow => {
        if (!targetIds.has(row.id) || row.duplicate_status === 'none') return row
        const matches = (row.duplicate_matches ?? []).map((match) =>
          !matchTransactionId || match.transaction_id === matchTransactionId
            ? { ...match, decision }
            : match
        )
        const decisions = matches.map((match) => match.decision ?? 'none')
        const rollup: CsvImportDuplicateDecision = decisions.some(
          (item) => item === 'confirmed_duplicate'
        )
          ? 'confirmed_duplicate'
          : decisions.length > 0 && decisions.every((item) => item === 'not_duplicate')
            ? 'not_duplicate'
            : matchTransactionId
              ? 'none'
              : decision
        return {
          ...row,
          duplicate_matches: matches,
          duplicate_decision: rollup,
          decision:
            rollup === 'confirmed_duplicate'
              ? 'exclude'
              : rollup === 'not_duplicate'
                ? 'include'
                : row.decision,
        }
      }
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map(patchDuplicate),
            }
          : current
      )
      setActiveRow((current) => (current ? patchDuplicate(current) : current))
      setDetailSidebarOpen(true)
      requestRowsRefresh({ silent: true })
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)
      setActionAnnouncement(
        decision === 'not_duplicate'
          ? `${rowIds.length.toLocaleString()} ${rowIds.length === 1 ? 'row' : 'rows'} kept as not duplicates.`
          : `${rowIds.length.toLocaleString()} ${rowIds.length === 1 ? 'row' : 'rows'} excluded as duplicates.`
      )
      return true
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(
          error instanceof Error ? error.message : 'Unable to update duplicate decision'
        )
      }
      return false
    } finally {
      setBulkPending(false)
    }
  }

  const handleBulkDuplicateDecision = async (
    decision: Exclude<CsvImportDuplicateDecision, 'none'>
  ) => {
    if (checkedRowIds.size === 0) return
    const updated = await applyDuplicateDecisionToRows([...checkedRowIds], decision)
    if (updated) setCheckedRowIds(new Set())
  }

  const toggleCheckedRow = useCallback((rowId: string) => {
    setCheckedRowIds((current) => {
      const next = new Set(current)
      if (next.has(rowId)) next.delete(rowId)
      else next.add(rowId)
      return next
    })
  }, [])

  const toggleCheckedAll = useCallback((ids: string[]) => {
    setCheckedRowIds((current) => {
      const allSelected = ids.length > 0 && ids.every((id) => current.has(id))
      if (allSelected) return new Set()
      return new Set(ids)
    })
  }, [])

  const handleResolveWithAi = async () => {
    if (
      checkedRowIds.size === 0 ||
      resolverWorking ||
      bulkPending ||
      pendingRowId ||
      refreshing
    ) {
      return
    }
    if (checkedRowIds.size > MAX_AI_RESOLUTION_ROWS) {
      setRequestError(
        `Select at most ${MAX_AI_RESOLUTION_ROWS.toLocaleString()} rows for Intelligence Resolve.`
      )
      return
    }
    const rowIds = [...checkedRowIds]
    setResolverPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const run = await startCsvReviewResolution(session.id, {
        version: currentVersion,
        row_ids: rowIds,
      })
      setResolutionRun(run)
      patchResolutionRows(run)
      setActionAnnouncement(
        `GLM 4.7 is resolving ${rowIds.length.toLocaleString()} selected ${rowIds.length === 1 ? 'row' : 'rows'}.`
      )
      if (run.status === 'ready') requestRowsRefresh({ silent: true })
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(
          error instanceof Error ? error.message : 'Unable to start AI review resolution'
        )
      }
    } finally {
      setResolverPending(false)
    }
  }

  const handleAcceptAiFixes = async () => {
    if (
      selectedReadyResolutions.rowIds.length === 0 ||
      resolvedSuggestionCount === 0 ||
      bulkPending
    ) {
      return
    }
    if (selectedReadyResolutions.rowIds.length > MAX_AI_RESOLUTION_ROWS) {
      setRequestError(
        `Accept at most ${MAX_AI_RESOLUTION_ROWS.toLocaleString()} resolved rows at a time.`
      )
      return
    }
    const acceptedRowIds = selectedReadyResolutions.rowIds
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const response = await acceptCsvReviewResolutionRows(
        session.id,
        currentVersion,
        acceptedRowIds
      )
      setCurrentVersion(response.session.version)
      setResolutionRun(null)
      onSessionChange(response.session)
      const acceptedIds = new Set(acceptedRowIds)
      setCheckedRowIds(
        (current) => new Set([...current].filter((rowId) => !acceptedIds.has(rowId)))
      )
      requestRowsRefresh({ silent: true })
      setActionAnnouncement(
        `${response.accepted_item_count.toLocaleString()} AI ${response.accepted_item_count === 1 ? 'fix' : 'fixes'} applied.`
      )
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to accept AI fixes')
      }
    } finally {
      setBulkPending(false)
    }
  }

  const handleAcceptSuggestionRun = async (runId: string) => {
    if (bulkPending) return
    setBulkPending(true)
    setRequestError(null)
    try {
      const run = resolutionRun?.id === runId ? resolutionRun : await getCsvReviewResolution(session.id, runId)
      const count = run.items.filter((item) => item.status === 'resolved').length
      const response = await acceptCsvReviewResolution(session.id, runId, currentVersion)
      setCurrentVersion(response.session.version)
      setResolutionRun(response.run)
      onSessionChange(response.session)
      setCheckedRowIds(new Set())
      requestRowsRefresh({ silent: true })
      setActionAnnouncement(
        `${count.toLocaleString()} AI ${count === 1 ? 'fix' : 'fixes'} applied.`
      )
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to accept AI fixes')
      }
    } finally {
      setBulkPending(false)
    }
  }

  const handleRejectSuggestion = async (itemId: string) => {
    if (bulkPending) return
    setBulkPending(true)
    setRequestError(null)
    try {
      const rejected = await rejectCsvReviewResolutionItem(session.id, itemId)
      setResolutionRun((current) =>
        current
          ? (() => {
              const items = current.items.map((item) => (item.id === itemId ? rejected : item))
              const hasRemaining = items.some(
                (item) => item.row_id === rejected.row_id && item.status === 'resolved'
              )
              return {
                ...current,
                row_statuses: {
                  ...current.row_statuses,
                  [rejected.row_id]: hasRemaining ? 'ready' : 'needs_user',
                },
                items,
              }
            })()
          : current
      )
      patchLoadedRow(rejected.row_id, (row) => {
        const suggestions = (row.suggestions ?? []).filter((item) => item.id !== itemId)
        return {
          ...row,
          ai_resolution_status: suggestions.length > 0 ? 'ready' : 'needs_user',
          suggestions,
        }
      })
    } catch (error: unknown) {
      setRequestError(error instanceof Error ? error.message : 'Unable to reject AI suggestion')
    } finally {
      setBulkPending(false)
    }
  }

  const handleBulkDecision = async (nextDecision: 'include' | 'exclude') => {
    if (checkedRowIds.size === 0 || bulkPending || pendingRowId || refreshing || !data) return
    const selectedIds = [...checkedRowIds]
    const currentData = data
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await runBulkMutation((version) =>
        updateCsvImportRowDecisions(session.id, {
          version,
          decisions: selectedIds.map((rowId) => ({
            row_id: rowId,
            decision: nextDecision,
          })),
        })
      )
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)
      setCheckedRowIds(new Set())

      const staysInFilter =
        rowFilter === 'all' ||
        rowFilter === nextDecision ||
        (rowFilter === 'to_review' && nextDecision !== 'exclude')
      const items = staysInFilter
        ? currentData.items.map((item) =>
            checkedRowIds.has(item.id) ? { ...item, decision: nextDecision } : item
          )
        : currentData.items.filter((item) => !checkedRowIds.has(item.id))
      const visibleSelectedCount = currentData.items.filter((item) =>
        checkedRowIds.has(item.id)
      ).length
      const removedCount = staysInFilter ? 0 : visibleSelectedCount
      const nextTotal = Math.max(0, currentData.total - removedCount)
      const nextPages = Math.max(1, Math.ceil(nextTotal / pageSize))
      setData({
        ...currentData,
        page: Math.min(currentData.page, nextPages),
        items,
        total: nextTotal,
        pages: nextPages,
      })
      if (page > nextPages) setPage(nextPages)
      setActiveRow((current) => {
        if (!current) return current
        if (!checkedRowIds.has(current.id)) return current
        return { ...current, decision: nextDecision }
      })
      setDetailSidebarOpen(true)
      setActionAnnouncement(
        `${selectedIds.length.toLocaleString()} ${
          selectedIds.length === 1 ? 'row' : 'rows'
        } ${nextDecision === 'include' ? 'included' : 'excluded'}. ${nextTotal.toLocaleString()} remaining.`
      )
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to update selected rows')
      }
    } finally {
      setBulkPending(false)
    }
  }

  const assignEntityToRows = async (
    rowIds: string[],
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ): Promise<boolean> => {
    if (rowIds.length === 0 || bulkPending || pendingRowId || refreshing || !data) return false
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await runBulkMutation((version) =>
        assignCsvImportRows(session.id, {
          version,
          row_ids: rowIds,
          field,
          ...(option.proposal_key
            ? { proposal_key: option.proposal_key }
            : { entity_id: option.id }),
        })
      )
      const entity = {
        id: option.proposal_key ? null : option.id,
        name: option.name,
        path:
          field === 'category'
            ? (option.path?.split(' / ').filter(Boolean) ?? [option.name])
            : undefined,
      }
      const targetIds = new Set(rowIds)
      // Patch the assigned entity for immediate feedback; issues and readiness
      // are server-derived, so refetch rows for the reconciled state.
      const patchAssigned = (row: CsvImportRow): CsvImportRow =>
        targetIds.has(row.id) ? withoutFieldIssues({ ...row, [field]: entity }, field) : row
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map(patchAssigned),
            }
          : current
      )
      setActiveRow((current) => (current ? patchAssigned(current) : current))
      setDetailSidebarOpen(true)
      requestRowsRefresh({ silent: true })
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)
      setActionAnnouncement(
        `${rowIds.length.toLocaleString()} ${
          rowIds.length === 1 ? 'row' : 'rows'
        } assigned to ${option.name}.`
      )
      return true
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : `Unable to update ${field}`)
      }
      return false
    } finally {
      setBulkPending(false)
    }
  }

  const handleBulkAssignment = async (
    field: 'account' | 'category',
    option: CsvImportAssignmentOption
  ) => {
    if (checkedRowIds.size === 0) return
    const updated = await assignEntityToRows([...checkedRowIds], field, option)
    if (updated) setCheckedRowIds(new Set())
  }

  const handleRowAssignment = (
    rowId: string,
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ) => {
    void assignEntityToRows([rowId], field, option)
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
        setRequestError(error instanceof Error ? error.message : 'Unable to save mapping')
      }
    } finally {
      setSetupPending(false)
    }
  }

  const handleAccountsConfirm = async (accounts: CsvImportAccountConfirmation[]) => {
    if (entityConfirmPending) return
    setEntityConfirmPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await confirmCsvImportAccounts(session.id, {
        version: currentVersion,
        accounts,
      })
      await queryClient.invalidateQueries({
        queryKey: getListAccountsAccountsGetQueryKey(),
      })
      setCurrentVersion(updatedSession.version)
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement('Accounts confirmed.')
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to confirm accounts')
      }
    } finally {
      setEntityConfirmPending(false)
    }
  }

  const handleCategoriesConfirm = async (payload: {
    source: 'csv' | 'strategy'
    strategyId: string | null
    tree: CsvImportCategoryTreeNode[]
  }) => {
    if (entityConfirmPending) return
    setEntityConfirmPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await confirmCsvImportCategories(session.id, {
        version: currentVersion,
        source: payload.source,
        strategy_id: payload.strategyId,
        tree: payload.tree,
      })
      setCurrentVersion(updatedSession.version)
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement('Categories confirmed.')
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to confirm categories')
      }
    } finally {
      setEntityConfirmPending(false)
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
      setCurrentVersion(updatedSession.version)
      setSurface('review')
      setConfirmPreview(null)
      setConfirmPreviewError(null)
      setApprovalSubmitted(false)
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement('Import state recovered from the staged rows.')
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

  const displayedFailure = requestError || session.error
  const commitFailure = isCommitFailure(session, displayedFailure)

  return (
    <section
      aria-label="CSV review workspace"
      className="flex h-full min-h-0 w-full flex-1 flex-col bg-white"
    >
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
              {userFacingImportFailure(session, displayedFailure)}
            </p>
            <Button
              type="button"
              size="sm"
              className="mt-5"
              disabled={retryPending}
              onClick={handleRetry}
            >
              {retryPending ? 'Recovering…' : commitFailure ? 'Return to review' : 'Retry analysis'}
            </Button>
          </div>
        </div>
      ) : effectiveSurface === 'committing' ? (
        <CommittingSurface
          session={session}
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
          canApprove={canApprove}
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
          previewRows={previewRows}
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
      ) : REVIEW_STATUSES.has(session.status) && !accountsConfirmed ? (
        <CsvImportAccountsConfirm
          session={session}
          pending={entityConfirmPending}
          error={requestError}
          onConfirm={(accounts) => void handleAccountsConfirm(accounts)}
        />
      ) : REVIEW_STATUSES.has(session.status) && !categoriesConfirmed ? (
        <CsvImportCategoriesConfirm
          session={session}
          pending={entityConfirmPending}
          error={requestError}
          onConfirm={(payload) => void handleCategoriesConfirm(payload)}
        />
      ) : REVIEW_STATUSES.has(session.status) ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 px-6 pb-2.5 pt-5 lg:px-8">
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex flex-wrap gap-2" role="group" aria-label="Row filter">
                {(
                  [
                    {
                      value: 'to_review' as const,
                      label: 'To review',
                      count: session.counts.to_review ?? session.counts.exceptions,
                      icon: AlertCircleIcon,
                      iconClassName: 'text-amber-500',
                    },
                    {
                      value: 'all' as const,
                      label: 'All rows',
                      count: session.counts.total,
                      icon: null,
                      iconClassName: null,
                    },
                    {
                      value: 'include' as const,
                      label: 'Included',
                      count: session.counts.included,
                      icon: Tick02Icon,
                      iconClassName: 'text-zinc-500',
                    },
                    {
                      value: 'exclude' as const,
                      label: 'Excluded',
                      count: session.counts.excluded,
                      icon: MinusSignIcon,
                      iconClassName: 'text-zinc-500',
                    },
                  ] as const
                ).map((option) => {
                  const selected = rowFilter === option.value
                  return (
                    <Button
                      key={option.value}
                      type="button"
                      variant="outline"
                      size="sm"
                      aria-pressed={selected}
                      onClick={() => {
                        setRowFilter(option.value)
                        setPage(1)
                      }}
                      className={cn(
                        'h-7 gap-1.5 rounded-full border-[0.5px] border-black/[0.08] px-3 text-[12px] shadow-none',
                        selected
                          ? 'bg-zinc-100 text-zinc-950 hover:bg-zinc-100'
                          : 'bg-white text-zinc-700 hover:bg-zinc-50'
                      )}
                    >
                      {option.icon ? (
                        <HugeiconsIcon
                          icon={option.icon}
                          size={13}
                          strokeWidth={1.8}
                          className={cn('shrink-0', option.iconClassName)}
                          aria-hidden
                        />
                      ) : null}
                      <span>{option.label}</span>
                      <span className="text-[11px] text-zinc-500">
                        {option.count.toLocaleString()}
                      </span>
                    </Button>
                  )
                })}
              </div>
              <span aria-hidden className="mx-1 h-4 w-px bg-zinc-200" />
              <div
                className="flex flex-wrap gap-2"
                role="group"
                aria-label="Transaction type filter"
              >
                {(
                  [
                    {
                      value: 'expense' as const,
                      label: 'Expense',
                      icon: ArrowUpRight01Icon,
                    },
                    {
                      value: 'income' as const,
                      label: 'Income',
                      icon: ArrowDownLeft01Icon,
                    },
                  ] as const
                ).map((option) => {
                  const selected = transactionTypeFilter === option.value
                  const count = data?.transaction_type_counts?.[option.value] ?? 0
                  return (
                    <Button
                      key={option.value}
                      type="button"
                      variant="outline"
                      size="sm"
                      aria-pressed={selected}
                      aria-label={`${option.label} ${count.toLocaleString()}`}
                      onClick={() => {
                        setTransactionTypeFilter((current) =>
                          current === option.value ? null : option.value
                        )
                        setPage(1)
                      }}
                      className={cn(
                        'h-7 gap-1.5 rounded-full border-[0.5px] border-black/[0.08] px-3 text-[12px] shadow-none',
                        selected
                          ? 'bg-zinc-100 text-zinc-950 hover:bg-zinc-100'
                          : 'bg-white text-zinc-700 hover:bg-zinc-50'
                      )}
                    >
                      <HugeiconsIcon
                        icon={option.icon}
                        size={13}
                        strokeWidth={1.8}
                        className="shrink-0 text-zinc-500"
                        aria-hidden
                      />
                      <span>{option.label}</span>
                      <span className="text-[11px] text-zinc-500">{count.toLocaleString()}</span>
                    </Button>
                  )
                })}
              </div>
              <span aria-hidden className="mx-1 h-4 w-px bg-zinc-200" />
              <div
                className="flex flex-wrap gap-2"
                role="group"
                aria-label="AI resolution filter"
              >
                {(
                  [
                    {
                      value: 'unprocessed' as const,
                      label: 'Unprocessed',
                      icon: CircleIcon,
                      iconClassName: 'text-zinc-400',
                      iconSize: 12,
                      iconStroke: 1.8,
                    },
                    {
                      value: 'resolved' as const,
                      label: 'Resolved',
                      icon: GitPullRequestCreateArrow,
                      iconClassName: 'text-emerald-500',
                      iconSize: 14,
                      iconStroke: 1.8,
                    },
                    {
                      value: 'needs_user' as const,
                      label: 'Needs you',
                      icon: GitPullRequestClosedIcon,
                      iconClassName: 'text-amber-500',
                      iconSize: 13,
                      iconStroke: 1.8,
                    },
                    {
                      value: 'failed' as const,
                      label: 'Failed',
                      icon: Alert02Icon,
                      iconClassName: 'text-red-500',
                      iconSize: 13,
                      iconStroke: 1.8,
                    },
                  ] as const
                ).map((option) => {
                  const selected = resolutionFilter === option.value
                  const count = data?.resolution_status_counts?.[option.value] ?? 0
                  return (
                    <Button
                      key={option.value}
                      type="button"
                      variant="outline"
                      size="sm"
                      aria-pressed={selected}
                      aria-label={`${option.label} ${count.toLocaleString()}`}
                      onClick={() => {
                        setResolutionFilter((current) =>
                          current === option.value ? null : option.value
                        )
                        setCheckedRowIds(new Set())
                        setRequestedBulkView(null)
                        setPage(1)
                      }}
                      className={cn(
                        'h-7 gap-1.5 rounded-full border-[0.5px] border-black/[0.08] px-3 text-[12px] shadow-none',
                        selected
                          ? 'bg-zinc-100 text-zinc-950 hover:bg-zinc-100'
                          : 'bg-white text-zinc-700 hover:bg-zinc-50'
                      )}
                    >
                      <HugeiconsIcon
                        icon={option.icon}
                        size={option.iconSize}
                        strokeWidth={option.iconStroke}
                        className={cn('shrink-0', option.iconClassName)}
                        aria-hidden
                      />
                      <span>{option.label}</span>
                      <span className="text-[11px] text-zinc-500">
                        {count.toLocaleString()}
                      </span>
                    </Button>
                  )
                })}
              </div>
              <span aria-hidden className="mx-1 h-4 w-px bg-zinc-200" />
              <div className="flex flex-wrap gap-2" role="group" aria-label="Detection filter">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-pressed={recurringOnly}
                  aria-label={`Recurring ${(data?.recurring_count ?? 0).toLocaleString()}`}
                  onClick={() => {
                    setRecurringOnly((current) => !current)
                    setCheckedRowIds(new Set())
                    setRequestedBulkView(null)
                    setPage(1)
                  }}
                  className={cn(
                    'h-7 gap-1.5 rounded-full border-[0.5px] border-black/[0.08] px-3 text-[12px] shadow-none',
                    recurringOnly
                      ? 'bg-zinc-100 text-zinc-950 hover:bg-zinc-100'
                      : 'bg-white text-zinc-700 hover:bg-zinc-50'
                  )}
                >
                  <HugeiconsIcon
                    icon={RepeatIcon}
                    size={13}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-500"
                    aria-hidden
                  />
                  <span>Recurring</span>
                  <span className="text-[11px] text-zinc-500">
                    {(data?.recurring_count ?? 0).toLocaleString()}
                  </span>
                </Button>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {refreshing ? (
                <output className="text-[10px] text-zinc-400">Updating rows…</output>
              ) : null}
              {session.mapping?.fields.length ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setShowSetup(true)}
                  className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none hover:bg-zinc-50"
                >
                  Mapping
                </Button>
              ) : null}
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-pressed={detailSidebarOpen}
                aria-label={detailSidebarOpen ? 'Hide row details' : 'Show row details'}
                title={detailSidebarOpen ? 'Hide row details' : 'Show row details'}
                onClick={() => setDetailSidebarOpen((open) => !open)}
                className="h-7 w-7 shrink-0 rounded-full border-[0.5px] border-black/[0.08] bg-white p-0 text-zinc-500 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
              >
                <HugeiconsIcon
                  icon={detailSidebarOpen ? LayoutAlignRightIcon : LayoutAlignLeftIcon}
                  size={16}
                  strokeWidth={1.6}
                  aria-hidden
                />
              </Button>
            </div>
          </div>

          {requestNotice ? (
            <output className="block shrink-0 border-b border-zinc-100 px-6 py-2 text-xs text-zinc-600 lg:px-8">
              {requestNotice}
            </output>
          ) : null}
          {session.status === 'needs_input' && (session.counts.committed ?? 0) > 0 ? (
            <output className="block shrink-0 border-b border-zinc-100 px-6 py-2 text-xs tabular-nums text-zinc-600 lg:px-8">
              {`${(session.counts.committed ?? 0).toLocaleString()} transactions are already imported. Fix the flagged rows below, then approve again to import the rest.`}
            </output>
          ) : null}
          {queueData &&
          queueData.items.length === 0 &&
          (!selectedRow || resolutionFilter !== null) ? (
            <div className="relative flex min-h-0 flex-1 flex-col">
              <div className="flex min-h-0 flex-1 items-center justify-center px-6 text-center">
                <div>
                  <HugeiconsIcon
                    icon={CheckmarkCircle02Icon}
                    size={22}
                    strokeWidth={1.5}
                    className="mx-auto text-zinc-400"
                    aria-hidden
                  />
                  <p className="mt-3 text-sm font-medium text-zinc-800">
                    No rows match this filter
                  </p>
                </div>
              </div>
              <ReviewApprovePill
                session={session}
                canApprove={canApprove}
                pendingCount={pendingCount}
                actionDisabled={pendingRowId !== null || approvePending}
                onContinue={() => void handleApprove()}
              />
            </div>
          ) : (
            <div className="relative flex min-h-0 flex-1 flex-col xl:flex-row">
              <div className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                <div className="min-h-0 flex-1 overflow-hidden">
                  {initialLoading && !data ? (
                    <InitialRowsSkeleton />
                  ) : queueData ? (
                    <CsvImportReviewQueue
                      data={queueData}
                      accounts={ledgerAccountsState.accounts}
                      recurringGrouped={recurringOnly}
                      activeRowId={selectedRowId}
                      selectedIds={checkedRowIds}
                      dimmedRowIds={dimmedRowIds}
                      refreshing={refreshing}
                      onActivate={activateRow}
                      onUpdateDescription={handleDescriptionUpdate}
                      onToggleSelect={toggleCheckedRow}
                      onToggleSelectAll={toggleCheckedAll}
                      buttonRefs={queueButtonRefs}
                    />
                  ) : null}
                </div>
                {!recurringOnly ? (
                  <CsvImportReviewBulkBar
                    selectedCount={checkedRowIds.size}
                    busy={
                      bulkPending || Boolean(pendingRowId) || refreshing || resolverWorking
                    }
                    resolverStatus={bulkResolverStatus}
                    resolvedCount={resolvedSuggestionCount}
                    onResolveWithAi={() => void handleResolveWithAi()}
                    onAcceptAiFixes={() => void handleAcceptAiFixes()}
                    onClear={() => {
                      setCheckedRowIds(new Set())
                      setRequestedBulkView(null)
                    }}
                    onAssignAccount={(option: CsvImportAssignmentOption) =>
                      void handleBulkAssignment('account', option)
                    }
                    onAssignCategory={(option: CsvImportAssignmentOption) =>
                      void handleBulkAssignment('category', option)
                    }
                    onInclude={() => void handleBulkDecision('include')}
                    onExclude={() => void handleBulkDecision('exclude')}
                    onNotDuplicate={() => void handleBulkDuplicateDecision('not_duplicate')}
                    onSkipDuplicates={() =>
                      void handleBulkDuplicateDecision('confirmed_duplicate')
                    }
                    requestedView={requestedBulkView}
                    onRequestedViewHandled={() => setRequestedBulkView(null)}
                    proposedAccountOptions={proposedAccountOptions}
                    proposedCategoryOptions={proposedCategoryOptions}
                  />
                ) : null}
                {data ? (
                  <div
                    className="absolute bottom-6 left-6 z-40 flex items-center gap-1 rounded-full bg-white/95 p-1.5 pl-4 shadow-[0_1px_2px_rgba(0,0,0,0.06),0_10px_30px_-12px_rgba(0,0,0,0.22)] backdrop-blur-xl"
                    data-csv-pagination-pill
                  >
                    <p className="mr-1 flex items-baseline gap-3 whitespace-nowrap text-[12px] font-medium tabular-nums text-zinc-700">
                      <span>
                        Page {data.page} of {totalPages}
                      </span>
                      <span className="text-zinc-400">
                        {data.total.toLocaleString()}{' '}
                        {recurringOnly
                          ? 'series'
                          : data.total === 1
                            ? 'row'
                            : 'rows'}
                      </span>
                    </p>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={page <= 1 || refreshing}
                      onClick={() => setPage((current) => Math.max(1, current - 1))}
                      className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
                    >
                      Previous
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={page >= totalPages || refreshing}
                      onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                      className="h-7 rounded-full border-[0.5px] border-black/[0.08] bg-white px-2.5 text-[12px] text-zinc-700 shadow-none"
                    >
                      Next
                    </Button>
                  </div>
                ) : null}
              </div>
              <aside
                aria-label="Selected CSV row"
                aria-hidden={!detailSidebarOpen}
                inert={!detailSidebarOpen ? true : undefined}
                className={cn(
                  'relative flex min-h-0 flex-col overflow-hidden border-t border-zinc-100 xl:shrink-0 xl:border-t-0',
                  reduceMotion
                    ? 'transition-none'
                    : 'transition-[width,min-height,max-height,flex-grow,flex-basis,border-color] duration-300 ease-in-out',
                  detailSidebarOpen
                    ? 'min-h-[240px] flex-[1.1_1_0%] xl:w-[clamp(420px,35%,520px)] xl:min-h-0 xl:flex-none'
                    : 'pointer-events-none min-h-0 max-h-0 flex-none border-transparent xl:max-h-none xl:w-0'
                )}
              >
                <div className="flex min-h-0 min-w-[min(100%,clamp(420px,35%,520px))] flex-1 flex-col xl:min-w-[clamp(420px,35%,520px)]">
                  {selectedRow ? (
                    <RowDetail
                      row={selectedRow}
                      pageRows={
                        selectedRow &&
                        !(data?.items.some((item) => item.id === selectedRow.id) ?? false)
                          ? [...(data?.items ?? []), selectedRow]
                          : (data?.items ?? [])
                      }
                      pending={pendingRowId === selectedRow.id || bulkPending}
                      reduceMotion={reduceMotion}
                      ledgerAccountsState={ledgerAccountsState}
                      categoryOptions={detailCategoryOptions}
                      onDecision={handleDecision}
                      onAssignEntity={(field, option) =>
                        handleRowAssignment(selectedRow.id, field, option)
                      }
                      proposedAccountOptions={proposedAccountOptions}
                      onUpdateCurrency={(currency) =>
                        void handleCurrencyUpdate(selectedRow.id, currency)
                      }
                      onUpdateSettlement={(amount, currency) =>
                        void handleSettlementUpdate(selectedRow.id, amount, currency)
                      }
                      onUpdateTransactionType={(transactionType) =>
                        void handleTransactionTypeUpdate(selectedRow.id, transactionType)
                      }
                      onDuplicateDecision={(decision, matchTransactionId) =>
                        void applyDuplicateDecisionToRows(
                          [selectedRow.id],
                          decision,
                          matchTransactionId
                        )
                      }
                      onAcceptSuggestionRun={(runId) => void handleAcceptSuggestionRun(runId)}
                      onRejectSuggestion={(itemId) => void handleRejectSuggestion(itemId)}
                    />
                  ) : (
                    <TransactionReviewDetailEmpty title="No row selected" />
                  )}
                </div>
              </aside>
              <ReviewApprovePill
                session={session}
                canApprove={canApprove}
                pendingCount={pendingCount}
                actionDisabled={pendingRowId !== null || approvePending}
                onContinue={() => void handleApprove()}
              />
            </div>
          )}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center px-6 py-12">
          <div className="w-full max-w-xl">
            <CsvImportJourney
              status={session.status}
              entitySetup={session.entity_setup}
              showStatusCopy={false}
            />
          </div>
        </div>
      )}
    </section>
  )
}
