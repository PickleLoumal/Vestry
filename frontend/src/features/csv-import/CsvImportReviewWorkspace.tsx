import { AccountAssignmentPicker } from '@/components/accounts/AccountAssignmentPicker'
import { AccountCardPill } from '@/components/accounts/AccountCardPill'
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
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { useCategories } from '@/features/categories/hooks'
import type { CategoryRecord } from '@/features/categories/types'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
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
  CheckmarkCircle01Icon,
  CheckmarkCircle02Icon,
  CircleIcon,
  GitMergeIcon,
  GitPullRequestClosedIcon,
  GitPullRequestCreateArrow,
  Invoice02Icon,
  Layers01Icon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  MinusSignIcon,
  PaymentSuccess01Icon,
  RepeatIcon,
  Tick02Icon,
  TransactionIcon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { motion, useReducedMotion } from 'framer-motion'
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { toast } from 'sonner'
import { CsvImportAccountsConfirm } from './CsvImportAccountsConfirm'
import { CsvImportCategoriesConfirm } from './CsvImportCategoriesConfirm'
import { CsvImportConfirmPill, csvImportCountLabel } from './CsvImportConfirmPill'
import { CsvImportJourney } from './CsvImportJourney'
import { CsvImportReviewBulkBar } from './CsvImportReviewBulkBar'
import { CsvImportReviewQueue } from './CsvImportReviewQueue'
import {
  CSV_IMPORT_TRANSACTION_TYPE_OPTIONS,
  CsvImportTransactionTypeSelect,
} from './CsvImportTransactionTypeSelect'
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
  getCsvImportRowsBatch,
  getCsvReviewResolution,
  getLatestActiveCsvReviewResolution,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  rejectCsvReviewResolutionItem,
  retryCsvImport,
  reviewCsvImportRecurringCandidate,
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
  CsvImportRecurringCandidate,
  CsvImportRecurringClassification,
  CsvImportRecurringDetails,
  CsvImportRecurringReviewField,
  CsvImportResolutionFilter,
  CsvImportRow,
  CsvImportRowReadinessBlocker,
  CsvImportRowTransactionType,
  CsvImportRowsResponse,
  CsvImportSession,
  CsvReviewResolutionRun,
} from './types'

const DEFAULT_PAGE_SIZE = 50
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
  direction: 'Transaction type',
  currency: 'Currency',
  account: 'Account',
  category: 'Category',
  merchant: 'Merchant',
  transaction_id: 'Transaction ID',
  balance: 'Balance',
}
type CsvImportMappingRole = CsvImportCanonicalField | 'category_parent' | 'category_child'

const MAPPING_ROLE_LABELS: Record<CsvImportMappingRole, string> = {
  ...FIELD_LABELS,
  account: 'Account name',
  category: 'Single category',
  category_parent: 'Parent category',
  category_child: 'Leaf',
}
/** L1 label for the category mapping branch (opens Multi / Single L2). */
const CATEGORY_TYPE_GROUP_LABEL = 'Category type'
const MAPPING_CASCADE_ROW_PX = 32
const CATEGORY_MULTI_ROLES = [
  'category_parent',
  'category_child',
] as const satisfies readonly CsvImportMappingRole[]
/**
 * L1 groups for the column-mapping cascade. Ordered by how bank CSVs are read:
 * what happened → money columns → FX settlement → ledger account → category.
 * Avoid L1 labels that collide with a child field name (e.g. never "Amount").
 * Category type uses a nested L2/L3 (Single vs Multiple → Parent / Leaf).
 */
const MAPPING_ROLE_GROUPS: Array<{
  label: string
  roles: CsvImportMappingRole[]
}> = [
  {
    label: 'Details',
    roles: ['date', 'description', 'merchant', 'transaction_id'],
  },
  {
    label: 'Money',
    roles: ['amount', 'debit', 'credit', 'currency', 'balance'],
  },
  {
    label: 'FX',
    roles: ['settled_amount', 'settled_currency', 'executed_fx_rate'],
  },
  {
    label: 'Account',
    roles: ['account', 'direction'],
  },
  {
    label: CATEGORY_TYPE_GROUP_LABEL,
    roles: ['category', 'category_parent', 'category_child'],
  },
]

function mappingSelectionSummary(roles: readonly CsvImportMappingRole[]): string {
  if (roles.length === 0) return ''
  if (roles.length === 1) return MAPPING_ROLE_LABELS[roles[0]]
  return `${roles.length} selected`
}
const MAPPING_ROLES = MAPPING_ROLE_GROUPS.flatMap((group) => group.roles)
const DEFERRED_ACCOUNT_QUESTION_IDS = new Set(['default_account', 'default_account_currency'])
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
  headerActionsContainer?: HTMLElement | null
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
  category_type_mismatch: 'category',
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

type CsvImportMappingEdits = Partial<Record<CsvImportMappingRole, string | null>>

function mappingRoleSources(
  mapping: CsvImportMapping,
  edits: CsvImportMappingEdits
): Map<CsvImportMappingRole, string> {
  const sources = new Map<CsvImportMappingRole, string>()
  for (const field of mapping.fields) {
    const debitCreditAmount =
      field.canonical_field === 'amount' &&
      (field.transformation === 'debit_credit' || mapping.amount_direction === 'debit_credit') &&
      field.source_columns.length >= 2
    if (debitCreditAmount) {
      sources.set('debit', field.source_columns[0])
      sources.set('credit', field.source_columns[1])
      continue
    }
    const hierarchicalCategory =
      field.canonical_field === 'category' &&
      (field.transformation === 'combine' || field.source_columns.length >= 2) &&
      field.source_columns.length >= 2
    if (hierarchicalCategory) {
      sources.set('category_parent', field.source_columns[0])
      sources.set('category_child', field.source_columns[1])
      continue
    }
    sources.set(field.canonical_field, field.source_columns[0])
  }
  for (const [role, source] of Object.entries(edits) as [
    CsvImportMappingRole,
    string | null | undefined,
  ][]) {
    if (source) sources.set(role, source)
    else sources.delete(role)
  }
  return sources
}

function fieldsForMappingUpdate(
  mapping: CsvImportMapping,
  edits: CsvImportMappingEdits
): CsvImportMapping['fields'] {
  const sources = mappingRoleSources(mapping, edits)
  const existing = new Map(mapping.fields.map((field) => [field.canonical_field, field]))
  const fields: CsvImportMapping['fields'] = []

  const debit = sources.get('debit')
  const credit = sources.get('credit')
  if (debit || credit) {
    if (debit) {
      fields.push({
        canonical_field: 'debit',
        source_columns: [debit],
        transformation: 'identity',
        confidence: 1,
      })
    }
    if (credit) {
      fields.push({
        canonical_field: 'credit',
        source_columns: [credit],
        transformation: 'identity',
        confidence: 1,
      })
    }
  } else {
    const amount = sources.get('amount')
    if (amount) {
      fields.push({
        ...(existing.get('amount') ?? {}),
        canonical_field: 'amount',
        source_columns: [amount],
        transformation: 'signed',
        confidence: existing.get('amount')?.confidence ?? 1,
      })
    }
  }

  const category = sources.get('category')
  const categoryParent = sources.get('category_parent')
  const categoryChild = sources.get('category_child')
  const categorySources = category
    ? [category]
    : [categoryParent, categoryChild].filter((source): source is string => Boolean(source))
  if (categorySources.length) {
    fields.push({
      ...(existing.get('category') ?? {}),
      canonical_field: 'category',
      source_columns: categorySources,
      transformation: categorySources.length > 1 ? 'combine' : 'identity',
      confidence: existing.get('category')?.confidence ?? 1,
    })
  }

  for (const role of MAPPING_ROLES) {
    if (
      role === 'amount' ||
      role === 'debit' ||
      role === 'credit' ||
      role === 'category' ||
      role === 'category_parent' ||
      role === 'category_child'
    ) {
      continue
    }
    const source = sources.get(role)
    if (!source) continue
    const prior = existing.get(role)
    fields.push({
      ...(prior ?? {}),
      canonical_field: role,
      source_columns: [source],
      transformation: prior?.transformation ?? mappingTransformation(role),
      confidence: prior?.confidence ?? 1,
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

function ReviewFilterGroup({
  label,
  ariaLabel,
  children,
}: {
  label: string
  ariaLabel: string
  children: ReactNode
}) {
  return (
    <fieldset className="grid min-h-7 grid-cols-[76px_minmax(0,1fr)] items-start gap-3">
      <legend className="sr-only">{ariaLabel}</legend>
      <span aria-hidden className="pt-[6px] text-[10px] font-normal tracking-normal text-zinc-400">
        {label}
      </span>
      <div className="flex min-w-0 flex-wrap gap-2">{children}</div>
    </fieldset>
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

const RECURRING_TYPE_OPTIONS: Array<{
  value: CsvImportRecurringClassification
  label: string
}> = [
  { value: 'subscription', label: 'Subscription' },
  { value: 'installment', label: 'Installment plan' },
  { value: 'not_recurring', label: 'Not recurring' },
]

const CADENCE_OPTIONS = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'yearly', label: 'Yearly' },
] as const

function RecurringSelectPill<T extends string>({
  value,
  options,
  ariaLabel,
  disabled,
  dashed = false,
  onChange,
}: {
  value: T
  options: ReadonlyArray<{ value: T; label: string }>
  ariaLabel: string
  disabled: boolean
  dashed?: boolean
  onChange: (value: T) => void
}) {
  const label = options.find((option) => option.value === value)?.label ?? value
  return (
    <span
      className={cn(
        metaPillClassName(!dashed, 'relative gap-1 pr-2 text-[12px] font-medium text-zinc-700'),
        disabled && 'pointer-events-none opacity-40'
      )}
    >
      <span className="pointer-events-none whitespace-nowrap">{label}</span>
      <HugeiconsIcon
        icon={ArrowDown01Icon}
        size={11}
        strokeWidth={1.7}
        className="pointer-events-none text-zinc-600"
        aria-hidden
      />
      <select
        value={value}
        disabled={disabled}
        aria-label={ariaLabel}
        onChange={(event) => onChange(event.target.value as T)}
        className="absolute inset-0 cursor-pointer opacity-0 disabled:cursor-not-allowed"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </span>
  )
}

function RecurringValuePill({
  value,
  fieldLabel,
  inputType,
  step,
  disabled,
  confirmed,
  suffix,
  onConfirm,
}: {
  value: string
  fieldLabel: string
  inputType: 'date' | 'number'
  step?: string
  disabled: boolean
  confirmed: boolean
  suffix?: string
  onConfirm: (value: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)
  useEffect(() => {
    setDraft(value)
    setEditing(false)
  }, [value])

  const save = () => {
    if (!draft.trim()) return
    onConfirm(draft.trim())
    setEditing(false)
  }
  const cancel = () => {
    setDraft(value)
    setEditing(false)
  }
  if (editing) {
    return (
      <span className="flex min-w-0 items-center gap-1.5">
        <input
          type={inputType}
          min={inputType === 'number' ? '0' : undefined}
          step={step}
          value={draft}
          disabled={disabled}
          aria-label={fieldLabel}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              save()
            } else if (event.key === 'Escape') {
              event.preventDefault()
              cancel()
            }
          }}
          className={cn(
            'h-6 min-w-0 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] tabular-nums text-zinc-700 outline-none transition-colors hover:border-zinc-400 focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200',
            inputType === 'number' ? 'w-14' : 'w-32'
          )}
        />
        <button
          type="button"
          disabled={disabled || !draft.trim()}
          onClick={save}
          className="h-6 rounded-full bg-zinc-900 px-2.5 text-[12px] font-medium text-white transition-[background-color,transform] hover:bg-zinc-700 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40"
        >
          Save
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={cancel}
          className="h-6 cursor-pointer rounded-full px-2 text-[12px] text-zinc-500 transition-colors hover:text-zinc-700 disabled:pointer-events-none"
        >
          Cancel
        </button>
      </span>
    )
  }
  if (!value) {
    return (
      <AddValuePill
        label={fieldLabel}
        ariaLabel={`Add ${fieldLabel.toLowerCase()}`}
        disabled={disabled}
        onClick={() => setEditing(true)}
      />
    )
  }
  if (!confirmed) {
    return (
      <PrefillPill
        confirmLabel={`Confirm ${fieldLabel.toLowerCase()} ${value}${suffix ? ` ${suffix}` : ''}`}
        dismissLabel={`Edit ${fieldLabel.toLowerCase()}`}
        disabled={disabled}
        onConfirm={() => onConfirm(value)}
        onDismiss={() => setEditing(true)}
      >
        <span className="tabular-nums">{value}</span>
        {suffix ? <span className="font-normal text-zinc-400">{suffix}</span> : null}
      </PrefillPill>
    )
  }
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => setEditing(true)}
      aria-label={`Edit ${fieldLabel.toLowerCase()}`}
      className={metaPillClassName(true, 'tabular-nums text-zinc-700 hover:text-zinc-900')}
    >
      {value}
      {suffix ? <span className="ml-1 text-zinc-400">{suffix}</span> : null}
    </button>
  )
}

function RecurringMoneyPill({
  value,
  currency,
  fieldLabel,
  disabled,
  confirmed,
  onConfirm,
}: {
  value: string
  currency: string
  fieldLabel: string
  disabled: boolean
  confirmed: boolean
  onConfirm: (value: string, currency: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)
  const [draftCurrency, setDraftCurrency] = useState(currency)

  useEffect(() => {
    setDraft(value)
    setDraftCurrency(currency)
    setEditing(false)
  }, [currency, value])

  const save = () => {
    if (!draft.trim() || !draftCurrency) return
    onConfirm(draft.trim(), draftCurrency)
    setEditing(false)
  }
  const cancel = () => {
    setDraft(value)
    setDraftCurrency(currency)
    setEditing(false)
  }
  const numericValue = Number(value)
  const moneyValue =
    Number.isFinite(numericValue) && currency ? (
      <MoneyParts
        amount={numericValue}
        currency={currency}
        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
      />
    ) : (
      <span className="tabular-nums">
        {value} {currency}
      </span>
    )

  if (editing) {
    return (
      <span className="flex min-w-0 items-center gap-1.5">
        <input
          type="number"
          min="0"
          step="any"
          value={draft}
          disabled={disabled}
          aria-label={fieldLabel}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              save()
            } else if (event.key === 'Escape') {
              event.preventDefault()
              cancel()
            }
          }}
          className={cn(
            'h-6 w-24 rounded-full bg-white px-2.5 text-[12px] tabular-nums text-zinc-700 outline-none focus-visible:ring-2 focus-visible:ring-zinc-200',
            draft ? 'border-[0.5px] border-black/[0.08]' : 'border border-dashed border-zinc-300'
          )}
        />
        <CurrencyPicker
          id={`csv-recurring-${fieldLabel.toLowerCase().replaceAll(' ', '-')}-currency`}
          value={draftCurrency}
          currencyCodes={CURRENCY_CODES}
          userCurrencyCodes={[currency].filter(Boolean)}
          disabled={disabled}
          variant="pill"
          dashed={!draftCurrency}
          ariaLabel={`${fieldLabel} currency`}
          onValueChange={setDraftCurrency}
        />
        <button
          type="button"
          disabled={disabled || !draft.trim() || !draftCurrency}
          onClick={save}
          className="h-6 rounded-full bg-zinc-900 px-2.5 text-[12px] font-medium text-white transition-[background-color,transform] hover:bg-zinc-700 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40"
        >
          Save
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={cancel}
          className="h-6 cursor-pointer rounded-full px-2 text-[12px] text-zinc-500 transition-colors hover:text-zinc-700 disabled:pointer-events-none"
        >
          Cancel
        </button>
      </span>
    )
  }

  if (!value) {
    return (
      <AddValuePill
        label={fieldLabel}
        ariaLabel={`Add ${fieldLabel.toLowerCase()}`}
        disabled={disabled}
        onClick={() => setEditing(true)}
      />
    )
  }

  if (!confirmed) {
    return (
      <PrefillPill
        confirmLabel={`Confirm ${fieldLabel.toLowerCase()} ${value} ${currency}`}
        dismissLabel={`Edit ${fieldLabel.toLowerCase()}`}
        disabled={disabled}
        onConfirm={() => onConfirm(value, currency)}
        onDismiss={() => setEditing(true)}
      >
        {moneyValue}
      </PrefillPill>
    )
  }

  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => setEditing(true)}
      aria-label={`Edit ${fieldLabel.toLowerCase()}`}
      className={metaPillClassName(true, 'tabular-nums text-zinc-700 hover:text-zinc-900')}
    >
      {moneyValue}
    </button>
  )
}

function RecurringReviewProperties({
  candidate,
  fallbackDate,
  pending,
  onSave,
}: {
  candidate: CsvImportRecurringCandidate
  fallbackDate?: string | null
  pending: boolean
  onSave: (
    candidateId: string,
    classification: CsvImportRecurringClassification,
    details: CsvImportRecurringDetails,
    confirmedFields: CsvImportRecurringReviewField[]
  ) => void
}) {
  const profileTimezone = useProfileTimezone()
  const initialClassification = candidate.classification ?? candidate.detected_kind
  const [classification, setClassification] =
    useState<CsvImportRecurringClassification>(initialClassification)
  const [details, setDetails] = useState<CsvImportRecurringDetails>(candidate.details)
  const [confirmedFields, setConfirmedFields] = useState<CsvImportRecurringReviewField[]>(
    candidate.confirmed_fields ?? []
  )
  const [typeEditing, setTypeEditing] = useState(false)
  const [cadenceEditing, setCadenceEditing] = useState(false)

  useEffect(() => {
    setClassification(candidate.classification ?? candidate.detected_kind)
    setDetails(candidate.details)
    setConfirmedFields(candidate.confirmed_fields ?? [])
    setTypeEditing(false)
    setCadenceEditing(false)
  }, [candidate])

  const isConfirmed = (field: CsvImportRecurringReviewField) => confirmedFields.includes(field)
  const persist = (
    nextClassification: CsvImportRecurringClassification,
    nextDetails: CsvImportRecurringDetails,
    field: CsvImportRecurringReviewField
  ) => {
    let nextConfirmed = [...new Set([...confirmedFields, field])]
    if (nextClassification !== classification) {
      nextConfirmed = nextConfirmed.filter((value) => value === 'recurring_type')
    }
    setClassification(nextClassification)
    setDetails(nextDetails)
    setConfirmedFields(nextConfirmed)
    onSave(candidate.id, nextClassification, nextDetails, nextConfirmed)
  }
  const updateField = (field: CsvImportRecurringReviewField, value: string | number) => {
    const nextDetails = { ...details, [field]: value }
    persist(classification, nextDetails, field)
  }
  const updateMoneyField = (
    field: Extract<CsvImportRecurringReviewField, 'installment_amount' | 'total_amount'>,
    value: string,
    currency: string
  ) => {
    persist(classification, { ...details, [field]: value, currency }, field)
  }
  const subscriptionSchedule = (
    frequency: 'weekly' | 'monthly' | 'quarterly' | 'yearly',
    effectiveFrom: string
  ): NonNullable<CsvImportRecurringDetails['schedule']> => {
    const parsed = new Date(`${effectiveFrom}T00:00:00`)
    const dayOfMonth = parsed.getUTCDate()
    const month = parsed.getUTCMonth() + 1
    const base = {
      frequency,
      effective_from: effectiveFrom,
      timezone: details.schedule?.timezone ?? profileTimezone,
    }
    if (frequency === 'weekly') {
      return { ...base, weekday: (parsed.getUTCDay() + 6) % 7 }
    }
    const calendar = { ...base, day_mode: 'day_of_month' as const, day_of_month: dayOfMonth }
    if (frequency === 'quarterly') {
      return { ...calendar, quarter_phase_month: ((month - 1) % 3) + 1 }
    }
    if (frequency === 'yearly') return { ...calendar, month_of_year: month }
    return calendar
  }
  const updateSubscriptionSchedule = (
    frequency: 'weekly' | 'monthly' | 'quarterly' | 'yearly',
    effectiveFrom: string
  ) => {
    persist(
      classification,
      { ...details, schedule: subscriptionSchedule(frequency, effectiveFrom) },
      'schedule'
    )
  }
  const changeType = (nextClassification: CsvImportRecurringClassification) => {
    const installmentTotal = details.installments_total ?? 12
    const nextDetails =
      nextClassification === 'installment'
        ? {
            ...details,
            frequency: details.frequency ?? 'monthly',
            installment_amount:
              details.installment_amount ??
              (candidate.amount !== null && candidate.amount !== undefined
                ? String(candidate.amount)
                : ''),
            installments_total: installmentTotal,
            installments_paid:
              details.installments_paid ??
              Math.min(candidate.occurrences, Math.max(1, installmentTotal - 1)),
            total_amount: details.total_amount ?? '',
          }
        : details
    setTypeEditing(false)
    persist(nextClassification, nextDetails, 'recurring_type')
  }
  const cadence =
    classification === 'subscription'
      ? (details.schedule?.frequency ?? 'monthly')
      : (details.frequency ?? 'monthly')
  const typeLabel =
    RECURRING_TYPE_OPTIONS.find((option) => option.value === classification)?.label ??
    classification
  const cadenceLabel = CADENCE_OPTIONS.find((option) => option.value === cadence)?.label ?? cadence

  return (
    <>
      <DetailPropertyRow
        label="Recurring type"
        icon={<HugeiconsIcon icon={RepeatIcon} size={14} strokeWidth={1.7} />}
      >
        <span className="flex w-full min-w-0 items-center gap-2">
          {!isConfirmed('recurring_type') && !typeEditing ? (
            <PrefillPill
              confirmLabel={`Confirm recurring type ${typeLabel}`}
              dismissLabel="Choose a different recurring type"
              disabled={pending}
              onConfirm={() => changeType(classification)}
              onDismiss={() => setTypeEditing(true)}
            >
              <span>{typeLabel}</span>
            </PrefillPill>
          ) : (
            <RecurringSelectPill
              value={classification}
              options={RECURRING_TYPE_OPTIONS}
              ariaLabel="Recurring type"
              disabled={pending}
              dashed={!isConfirmed('recurring_type')}
              onChange={changeType}
            />
          )}
          {!isConfirmed('recurring_type') ? (
            <FieldIssueIcon message="Confirm recurring type." />
          ) : null}
        </span>
      </DetailPropertyRow>

      {classification !== 'not_recurring' ? (
        <>
          <DetailPropertyRow
            label="Cadence"
            icon={<HugeiconsIcon icon={RepeatIcon} size={14} strokeWidth={1.7} />}
          >
            <span className="flex w-full min-w-0 items-center gap-2">
              {!isConfirmed(classification === 'subscription' ? 'schedule' : 'frequency') &&
              !cadenceEditing ? (
                <PrefillPill
                  confirmLabel={`Confirm cadence ${cadenceLabel}`}
                  dismissLabel="Choose a different cadence"
                  disabled={pending}
                  onConfirm={() =>
                    classification === 'subscription'
                      ? updateSubscriptionSchedule(
                          cadence,
                          details.schedule?.effective_from ?? fallbackDate ?? ''
                        )
                      : updateField('frequency', cadence)
                  }
                  onDismiss={() => setCadenceEditing(true)}
                >
                  <span>{cadenceLabel}</span>
                </PrefillPill>
              ) : (
                <RecurringSelectPill
                  value={cadence}
                  options={CADENCE_OPTIONS}
                  ariaLabel="Recurring cadence"
                  disabled={pending}
                  dashed={
                    !isConfirmed(classification === 'subscription' ? 'schedule' : 'frequency')
                  }
                  onChange={(value) => {
                    setCadenceEditing(false)
                    if (classification === 'subscription') {
                      updateSubscriptionSchedule(
                        value as 'weekly' | 'monthly' | 'quarterly' | 'yearly',
                        details.schedule?.effective_from ?? fallbackDate ?? ''
                      )
                    } else {
                      updateField('frequency', value)
                    }
                  }}
                />
              )}
              {!isConfirmed(classification === 'subscription' ? 'schedule' : 'frequency') ? (
                <FieldIssueIcon message="Confirm the recurring cadence." />
              ) : null}
            </span>
          </DetailPropertyRow>
          {classification === 'subscription' ? (
            <DetailPropertyRow
              label="Rule effective"
              icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            >
              <span className="flex w-full min-w-0 items-center gap-2">
                <RecurringValuePill
                  value={details.schedule?.effective_from ?? fallbackDate ?? ''}
                  fieldLabel="Rule effective date"
                  inputType="date"
                  disabled={pending}
                  confirmed={isConfirmed('schedule')}
                  onConfirm={(value) =>
                    updateSubscriptionSchedule(details.schedule?.frequency ?? 'monthly', value)
                  }
                />
                {!isConfirmed('schedule') ? (
                  <FieldIssueIcon message="Confirm the recurring schedule." />
                ) : null}
              </span>
            </DetailPropertyRow>
          ) : null}
        </>
      ) : null}

      {classification === 'installment' ? (
        <>
          <DetailPropertyRow
            label="Payment per period"
            icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          >
            <span className="flex w-full min-w-0 items-center gap-2">
              <RecurringMoneyPill
                value={details.installment_amount ?? ''}
                currency={details.currency ?? candidate.currency ?? ''}
                fieldLabel="Payment per period"
                disabled={pending}
                confirmed={isConfirmed('installment_amount')}
                onConfirm={(value, currency) =>
                  updateMoneyField('installment_amount', value, currency)
                }
              />
              {!isConfirmed('installment_amount') ? (
                <FieldIssueIcon message="Confirm the payment per period." />
              ) : null}
            </span>
          </DetailPropertyRow>
          <DetailPropertyRow
            label="Total installments"
            iconTooltip="Total installments"
            icon={<HugeiconsIcon icon={Layers01Icon} size={14} strokeWidth={1.7} />}
          >
            <span className="flex w-full min-w-0 items-center gap-2">
              <RecurringValuePill
                value={
                  details.installments_total !== null && details.installments_total !== undefined
                    ? String(details.installments_total)
                    : ''
                }
                fieldLabel="Total installments"
                inputType="number"
                step="1"
                disabled={pending}
                confirmed={isConfirmed('installments_total')}
                onConfirm={(value) => updateField('installments_total', Number(value))}
              />
              {!isConfirmed('installments_total') ? (
                <FieldIssueIcon message="Confirm the total number of installments." />
              ) : null}
            </span>
          </DetailPropertyRow>
          <DetailPropertyRow
            label="Already paid"
            iconTooltip="Already paid"
            icon={<HugeiconsIcon icon={PaymentSuccess01Icon} size={14} strokeWidth={1.7} />}
          >
            <span className="flex w-full min-w-0 items-center gap-2">
              <RecurringValuePill
                value={
                  details.installments_paid !== null && details.installments_paid !== undefined
                    ? String(details.installments_paid)
                    : ''
                }
                fieldLabel="Already paid"
                inputType="number"
                step="1"
                disabled={pending}
                confirmed={isConfirmed('installments_paid')}
                onConfirm={(value) => updateField('installments_paid', Number(value))}
              />
              {!isConfirmed('installments_paid') ? (
                <FieldIssueIcon message="Confirm how many installments have already been paid." />
              ) : null}
            </span>
          </DetailPropertyRow>
          <DetailPropertyRow
            label="Total repayment"
            iconTooltip="Total repayment"
            icon={<HugeiconsIcon icon={Invoice02Icon} size={14} strokeWidth={1.7} />}
          >
            <span className="flex w-full min-w-0 items-center gap-2">
              <RecurringMoneyPill
                value={details.total_amount ?? ''}
                currency={details.currency ?? candidate.currency ?? ''}
                fieldLabel="Total repayment"
                disabled={pending}
                confirmed={isConfirmed('total_amount')}
                onConfirm={(value, currency) => updateMoneyField('total_amount', value, currency)}
              />
              {!isConfirmed('total_amount') ? (
                <FieldIssueIcon message="Enter the total repayment; it cannot be inferred reliably." />
              ) : null}
            </span>
          </DetailPropertyRow>
        </>
      ) : null}
    </>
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
  recurringPending = false,
  onReviewRecurring,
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
  recurringPending?: boolean
  onReviewRecurring: (
    candidateId: string,
    classification: CsvImportRecurringClassification,
    details: CsvImportRecurringDetails,
    confirmedFields: CsvImportRecurringReviewField[]
  ) => void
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
  const categoryPresent = Boolean(row.category)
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
    ? (CSV_IMPORT_TRANSACTION_TYPE_OPTIONS.find(
        (option) => option.value === suggestedTransactionType
      )?.label ?? suggestedTransactionType)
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
  // Category presence satisfies only missing_category. A selected category can
  // still be incompatible with the transaction type and must stay anchored here.
  const categoryBlockers = row.category?.name
    ? readinessBlockers.filter((blocker) => blocker.code !== 'missing_category')
    : readinessBlockers
  const categoryIssue = !transfer ? fieldFlag(reasons, categoryBlockers, 'category') : undefined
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
  const currencyControl =
    currencySuggestion && suggestedCurrency ? (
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
            <RecurringReviewProperties
              candidate={row.recurring}
              fallbackDate={row.date}
              pending={pending || recurringPending}
              onSave={onReviewRecurring}
            />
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
                        userCurrencyCodes={[row.currency ?? '', row.settled_currency ?? ''].filter(
                          Boolean
                        )}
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
                  account={row.account ? accountMetaFor(row.account) : null}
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
                    account={row.counter_account ? accountMetaFor(row.counter_account) : null}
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
                  account={row.account ? accountMetaFor(row.account) : null}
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
            label="Transaction type"
            icon={<HugeiconsIcon icon={TransactionIcon} size={14} strokeWidth={1.7} />}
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
                <CsvImportTransactionTypeSelect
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
                <FieldIssueIcon message={directionIssue.message} blocker={directionIssue.blocker} />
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
          {categorySuggestion && suggestedCategoryName ? (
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
          ) : categoryPresent && row.category ? (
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
                          const category = subcategoryOptions.find((item) => item.id === categoryId)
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
  mappingEdits: CsvImportMappingEdits
  pending: boolean
  required: boolean
  onQuestionChange: (id: string, value: string) => void
  onMappingChange: (edits: CsvImportMappingEdits) => void
  onCancel: () => void
  onSubmit: () => void
}) {
  const questions = (session.questions ?? []).filter(
    (question) => question.id !== 'rows' && !DEFERRED_ACCOUNT_QUESTION_IDS.has(question.id)
  )
  const answerableQuestions = questions.filter(
    (question) => optionsForQuestion(question, rawHeaders).length > 0
  )
  const reviewOnlyQuestions = questions.filter(
    (question) => optionsForQuestion(question, rawHeaders).length === 0
  )
  const allQuestionsAnswered = answerableQuestions.every((question) =>
    Boolean(questionAnswers[question.id])
  )
  const canSubmit = Boolean(session.mapping) && allQuestionsAnswered
  const mappedCanonicalFields = new Set(
    (session.mapping?.fields ?? []).map((field) => field.canonical_field)
  )
  const optionalFxFields = FX_MAPPING_FIELDS.filter((field) => !mappedCanonicalFields.has(field))
  const roleSources = session.mapping
    ? mappingRoleSources(session.mapping, mappingEdits)
    : new Map<CsvImportMappingRole, string>()
  const assignmentByHeader = new Map<string, CsvImportMappingRole>()
  for (const [role, header] of roleSources) assignmentByHeader.set(header, role)
  const occupiedRoles = new Set(roleSources.keys())
  const mappingColumns = Array.from(new Set([...rawHeaders, ...assignmentByHeader.keys()]))

  const updateColumnAssignment = (header: string, nextRole: CsvImportMappingRole | '') => {
    const next: CsvImportMappingEdits = { ...mappingEdits }
    for (const [role, source] of roleSources) {
      if (source === header) next[role] = null
    }
    if (nextRole) {
      if (nextRole === 'category') {
        next.category_parent = null
        next.category_child = null
      } else if (nextRole === 'category_parent' || nextRole === 'category_child') {
        next.category = null
      } else if (nextRole === 'amount') {
        next.debit = null
        next.credit = null
      } else if (nextRole === 'debit' || nextRole === 'credit') {
        next.amount = null
      }
      next[nextRole] = header
    }
    onMappingChange(next)
  }

  const hasSecondarySetup =
    answerableQuestions.length > 0 ||
    reviewOnlyQuestions.length > 0 ||
    (Boolean(session.mapping?.requires_historical_fx_input) && optionalFxFields.length > 0)
  const mappingColumnMinWidthRem = 9
  const mappingColumnGapRem = 1
  const mappingGridStyle = {
    gridTemplateColumns: `repeat(${mappingColumns.length}, minmax(${mappingColumnMinWidthRem}rem, 1fr))`,
  } as const
  const mappingCanvasStyle = {
    minWidth: `${Math.max(
      0,
      mappingColumns.length * mappingColumnMinWidthRem +
        (mappingColumns.length - 1) * mappingColumnGapRem
    )}rem`,
  } as const

  const mappedCount = roleSources.size

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div className="relative min-h-0 flex-1 overflow-y-auto pb-24">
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
                            onChange={(event) => updateColumnAssignment(event.target.value, field)}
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

              {/* overflow-x creates a scrollport that also clips Y; pad so pill borders stay visible.
                  Left/right white fades soften the hard clip (same idea as the preview bottom fade). */}
              <div className="relative w-full max-w-[min(100%,1200px)]">
                <div className="scrollbar-hide overflow-x-auto px-1 pb-2 pt-2">
                  <div className="mx-auto w-full" style={mappingCanvasStyle}>
                    <div
                      className="grid gap-x-4"
                      style={mappingGridStyle}
                      data-csv-column-mapping-grid
                    >
                      {mappingColumns.map((header) => {
                        const assigned = assignmentByHeader.get(header)
                        return (
                          <div key={`field-${header}`} className="flex min-w-0 justify-center">
                            <ColumnMappingPicker
                              header={header}
                              value={assigned ?? ''}
                              occupiedRoles={occupiedRoles}
                              pending={pending}
                              onChange={(nextRole) => updateColumnAssignment(header, nextRole)}
                            />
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
                            className="min-w-0 truncate px-1.5 text-xs font-medium text-zinc-700"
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
                              className="min-w-0 truncate px-1.5 py-2 text-xs tabular-nums text-zinc-600"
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
                      <div className="mt-3 flex justify-center">
                        <output className="inline-flex items-center gap-1.5 rounded-full border-[0.5px] border-black/[0.08] bg-transparent px-2.5 py-1 text-xs text-zinc-500">
                          <HugeiconsIcon
                            icon={AlertCircleIcon}
                            size={13}
                            strokeWidth={1.8}
                            className="shrink-0 text-amber-500"
                            aria-hidden
                          />
                          File preview is unavailable until the first analysis finishes.
                        </output>
                      </div>
                    ) : null}
                  </div>
                </div>
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-y-0 left-0 w-12 bg-gradient-to-r from-white to-transparent"
                />
                <div
                  aria-hidden
                  className="pointer-events-none absolute inset-y-0 right-0 w-12 bg-gradient-to-l from-white to-transparent"
                />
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

      <CsvImportConfirmPill
        countIcon={CheckmarkCircle01Icon}
        countLabel={csvImportCountLabel(mappedCount, 'map', 'maps')}
        actionLabel={pending ? 'Saving…' : 'Save mapping'}
        disabled={!canSubmit || pending}
        onAction={onSubmit}
        secondaryAction={
          required
            ? undefined
            : {
                label: 'Back to row review',
                disabled: pending,
                onClick: onCancel,
              }
        }
      />
    </div>
  )
}

function ColumnMappingPicker({
  header,
  value,
  occupiedRoles,
  pending,
  onChange,
}: {
  header: string
  value: CsvImportMappingRole | ''
  occupiedRoles: ReadonlySet<CsvImportMappingRole>
  pending: boolean
  onChange: (value: CsvImportMappingRole | '') => void
}) {
  const [open, setOpen] = useState(false)
  const [cascade, setCascade] = useState<string | null>(null)
  /** L3 under Category type → Multiple category. */
  const [categoryMultiOpen, setCategoryMultiOpen] = useState(false)
  const assigned = Boolean(value)
  const activeGroupIndex = cascade
    ? MAPPING_ROLE_GROUPS.findIndex((group) => group.label === cascade)
    : -1
  const activeGroup = activeGroupIndex >= 0 ? MAPPING_ROLE_GROUPS[activeGroupIndex] : null
  const isCategoryTypeGroup = activeGroup?.label === CATEGORY_TYPE_GROUP_LABEL
  const selectedMultiRoles = CATEGORY_MULTI_ROLES.filter((role) => occupiedRoles.has(role))

  const pickRole = (role: CsvImportMappingRole) => {
    const isCurrent = role === value
    const occupied = occupiedRoles.has(role) && !isCurrent
    if (occupied) return
    // Re-clicking the active role clears the mapping (unchecked = not imported).
    // Keep the menu open so the user can map several fields; only outside click dismisses.
    onChange(isCurrent ? '' : role)
  }

  const handleOpenChange = (next: boolean) => {
    setOpen(next)
    if (!next) {
      setCascade(null)
      setCategoryMultiOpen(false)
    }
  }

  const renderRoleOption = (role: CsvImportMappingRole) => {
    const isCurrent = role === value
    const occupied = occupiedRoles.has(role) && !isCurrent
    return (
      <VestrySelectionMenuOption
        key={role}
        label={MAPPING_ROLE_LABELS[role]}
        selected={isCurrent || occupied}
        disabled={occupied}
        className={
          occupied
            ? 'cursor-not-allowed text-zinc-400 [&>span:last-child]:text-zinc-300'
            : undefined
        }
        onSelect={() => pickRole(role)}
      />
    )
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <button
          type="button"
          value={value}
          aria-label={`Vestry field for ${header}`}
          aria-expanded={open}
          disabled={pending}
          className={cn(
            'inline-flex h-6 max-w-full items-center gap-2 truncate rounded-full bg-white pl-3 pr-2.5 text-xs font-medium outline-none transition-[border-color,box-shadow] focus-visible:ring-2 focus-visible:ring-zinc-200 disabled:opacity-50',
            assigned
              ? 'border-[0.5px] border-black/[0.12] text-zinc-800'
              : 'border border-dashed border-zinc-300 text-zinc-400 hover:border-zinc-400',
            open && 'bg-zinc-100'
          )}
        >
          <span className="truncate">{value ? MAPPING_ROLE_LABELS[value] : 'Not imported'}</span>
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={12}
            strokeWidth={1.7}
            className="shrink-0 text-zinc-400"
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="center"
        side="bottom"
        sideOffset={8}
        aria-label={`Choose Vestry field for ${header}`}
        className="w-[200px] overflow-visible pt-1 pb-1"
      >
        <div className="relative flex flex-col">
          {MAPPING_ROLE_GROUPS.map((group) => {
            const selectedInGroup = group.roles.filter((role) => occupiedRoles.has(role))
            return (
              <VestrySelectionMenuNavRow
                key={group.label}
                label={group.label}
                value={mappingSelectionSummary(selectedInGroup)}
                active={cascade === group.label}
                onSelect={() => {
                  setCascade((current) => {
                    const next = current === group.label ? null : group.label
                    if (next !== CATEGORY_TYPE_GROUP_LABEL) setCategoryMultiOpen(false)
                    return next
                  })
                }}
              />
            )
          })}

          {activeGroup && !isCategoryTypeGroup ? (
            <VestrySelectionMenuCascade
              side="right"
              style={{ top: activeGroupIndex * MAPPING_CASCADE_ROW_PX }}
              aria-label={activeGroup.label}
              className="pt-1"
            >
              {activeGroup.roles.map((role) => renderRoleOption(role))}
            </VestrySelectionMenuCascade>
          ) : null}

          {isCategoryTypeGroup ? (
            <>
              {/*
                L3 must be a sibling of L2 (not nested) — same pattern as
                transaction main-filter category cascades / stackIndex.
              */}
              <VestrySelectionMenuCascade
                side="right"
                style={{ top: activeGroupIndex * MAPPING_CASCADE_ROW_PX }}
                aria-label={CATEGORY_TYPE_GROUP_LABEL}
                className="pt-1"
                reserveColumns={categoryMultiOpen ? 2 : 1}
              >
                <VestrySelectionMenuNavRow
                  label="Multiple category"
                  value={mappingSelectionSummary(selectedMultiRoles)}
                  active={categoryMultiOpen}
                  onSelect={() => setCategoryMultiOpen((current) => !current)}
                />
                {renderRoleOption('category')}
              </VestrySelectionMenuCascade>

              {categoryMultiOpen ? (
                <VestrySelectionMenuCascade
                  side="right"
                  stackIndex={1}
                  reserveColumns={2}
                  style={{ top: activeGroupIndex * MAPPING_CASCADE_ROW_PX }}
                  aria-label="Multiple category"
                  className="pt-1"
                >
                  {CATEGORY_MULTI_ROLES.map((role) => renderRoleOption(role))}
                </VestrySelectionMenuCascade>
              ) : null}
            </>
          ) : null}
        </div>
      </VestrySelectionMenuContent>
    </Popover>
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
  const countLabel = canApprove ? (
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
  )

  return (
    <CsvImportConfirmPill
      data-csv-approve-pill
      countLabel={countLabel}
      actionLabel="Confirm & import"
      disabled={!canApprove || actionDisabled}
      onAction={onContinue}
    />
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
        <p className="text-[13px] font-medium leading-5 text-zinc-800">
          {handoffPending ? 'Starting import…' : 'Importing to ledger'}
        </p>
        <p
          className="mt-1 text-[12px] leading-5 tabular-nums text-zinc-500"
          aria-live="polite"
          aria-atomic
        >
          {valueText}
        </p>
        <div
          className="mx-auto mt-5 h-1.5 w-full overflow-hidden rounded-full bg-zinc-100"
          role="progressbar"
          tabIndex={0}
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
  headerActionsContainer,
}: CsvImportReviewWorkspaceProps) {
  const reduceMotion = Boolean(useReducedMotion())
  const queryClient = useQueryClient()
  const ledgerAccountsState = useLedgerAccounts()
  type RowFilter = 'to_review' | 'all' | 'include' | 'exclude'
  type TransactionTypeFilter = Extract<CsvImportRowTransactionType, 'expense' | 'income'>
  const sessionRowReviewCount =
    typeof session.counts.to_review === 'number'
      ? Math.max(0, session.counts.to_review)
      : Math.max(0, session.counts.total - session.counts.included - session.counts.excluded)
  const recurringCandidateCount = session.recurring_candidates?.length ?? 0
  const initialRowFilter: RowFilter =
    session.status === 'needs_input' || sessionRowReviewCount > 0 ? 'to_review' : 'all'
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
  const previousReviewCountRef = useRef(sessionRowReviewCount)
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
  const [pendingRecurringCandidateId, setPendingRecurringCandidateId] = useState<string | null>(
    null
  )
  const [bulkPending, setBulkPending] = useState(false)
  const [resolutionRun, setResolutionRun] = useState<CsvReviewResolutionRun | null>(null)
  const resolutionRunRef = useRef<CsvReviewResolutionRun | null>(null)
  const resolutionRequestEpochRef = useRef(0)
  const [resolverPending, setResolverPending] = useState(false)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [requestNotice, setRequestNotice] = useState<string | null>(null)
  const [actionAnnouncement, setActionAnnouncement] = useState('')
  const [approvePending, setApprovePending] = useState(false)
  const [approvalSubmitted, setApprovalSubmitted] = useState(false)
  const [retryPending, setRetryPending] = useState(false)
  const [proposalGroups, setProposalGroups] = useState<ProposalGroupView[]>([])
  const [proposalPendingGroupId, setProposalPendingGroupId] = useState<string | null>(null)
  const [proposalLoading, setProposalLoading] = useState(false)
  const [proposalError, setProposalError] = useState<string | null>(null)
  const [rowsRefreshNonce, setRowsRefreshNonce] = useState(0)
  const [localSetupOpen, setLocalSetupOpen] = useState(false)
  const [setupPending, setSetupPending] = useState(false)
  const [entityConfirmPending, setEntityConfirmPending] = useState(false)
  const [questionAnswers, setQuestionAnswers] = useState<Record<string, string>>(
    () => session.mapping?.answers ?? {}
  )
  const [mappingEdits, setMappingEdits] = useState<CsvImportMappingEdits>({})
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
    resolutionRunRef.current = resolutionRun
  }, [resolutionRun])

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
      if (next.size === prev.size && [...next].every(([id, row]) => prev.get(id) === row)) {
        return prev
      }
      return next
    })
  }, [checkedRowIds, data?.items])

  // Checked ids with no cached body are hydrated in one bounded request.
  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) return
    const missing = [...checkedRowIds].filter(
      (id) => !retainedSelectedRows.has(id) && !(data?.items.some((row) => row.id === id) ?? false)
    )
    if (missing.length === 0) return
    const controller = new AbortController()
    void getCsvImportRowsBatch(session.id, missing, controller.signal)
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
      const rowStatus = run.row_statuses[row.id] as CsvImportRow['ai_resolution_status']
      const status =
        run.status === 'failed'
          ? 'failed'
          : (rowStatus ?? (run.status === 'ready' ? 'needs_user' : run.status))
      return {
        ...row,
        ai_resolution_status: status,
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
        const base = next.get(id) ?? dataRef.current?.items.find((row) => row.id === id) ?? null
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
    () =>
      (session.questions ?? []).filter(
        (question) => question.id !== 'rows' && !DEFERRED_ACCOUNT_QUESTION_IDS.has(question.id)
      ),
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
  const mappingConfirmed = Boolean(session.entity_setup?.mapping_confirmed_at)
  const setupRequired =
    REVIEW_STATUSES.has(session.status) &&
    (!mappingConfirmed || (session.status === 'needs_input' && actionableQuestions.length > 0))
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
  const pendingCount = sessionRowReviewCount
  const canApprove =
    session.status === 'ready' &&
    pendingCount === 0 &&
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
        : 'review'
  const resolverWorking =
    resolverPending || resolutionRun?.status === 'queued' || resolutionRun?.status === 'working'
  const requestedResolutionMatchesSelection = Boolean(
    resolutionRun &&
      resolutionRun.selected_row_ids.length === checkedRowIds.size &&
      resolutionRun.selected_row_ids.every((rowId) => checkedRowIds.has(rowId))
  )
  const resolvedRunRowIds = new Set(
    Object.entries(resolutionRun?.row_statuses ?? {})
      .filter(([, status]) => status === 'ready')
      .map(([rowId]) => rowId)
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
    selectedReadyResolutions.rowIds.length > 0 ? 'ready' : (selectedResolutionRun?.status ?? null)
  const resolvedSuggestionCount = selectedReadyResolutions.suggestionCount

  const rawHeaders = useMemo(() => {
    const populated = new Set<string>()
    for (const row of data?.items ?? []) {
      for (const [key, value] of Object.entries(row.raw ?? {})) {
        if (value?.trim()) populated.add(key)
      }
    }
    const values = new Set(populated)
    // A mapped column remains visible even if the loaded preview page is empty,
    // so the user can inspect or deliberately unmap the persisted contract.
    for (const field of session.mapping?.fields ?? [])
      for (const source of field.source_columns) values.add(source)
    return Array.from(values)
  }, [data?.items, session.mapping?.fields])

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
    resolutionRequestEpochRef.current += 1
    resolutionRunRef.current = null
    setData(null)
    hasLoadedRowsRef.current = false
    setPage(1)
    setRowFilter(
      session.status === 'needs_input' || sessionRowReviewCount > 0 ? 'to_review' : 'all'
    )
    setTransactionTypeFilter(null)
    setResolutionFilter(null)
    setRecurringOnly(false)
    previousReviewCountRef.current = sessionRowReviewCount
    setActiveRow(null)
    setDetailSidebarOpen(false)
    setCheckedRowIds(new Set())
    setResolutionRun(null)
    setResolverPending(false)
    setShowSetup(setupRequired)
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

  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) return
    const controller = new AbortController()
    const requestEpoch = ++resolutionRequestEpochRef.current
    void getLatestActiveCsvReviewResolution(session.id, controller.signal)
      .then((run) => {
        if (
          controller.signal.aborted ||
          requestEpoch !== resolutionRequestEpochRef.current ||
          run === null ||
          resolutionRunRef.current !== null
        ) {
          return
        }
        resolutionRunRef.current = run
        setResolutionRun(run)
        setCheckedRowIds(new Set(run.selected_row_ids))
        patchResolutionRows(run)
      })
      .catch(() => undefined)
    return () => controller.abort()
  }, [patchResolutionRows, session.id, session.status])

  // Analysis can finish without changing the session id. Route to the one
  // unified review queue when its authoritative count becomes non-zero.
  useEffect(() => {
    const previousCount = previousReviewCountRef.current
    previousReviewCountRef.current = sessionRowReviewCount
    if (previousCount === 0 && sessionRowReviewCount > 0) {
      setRowFilter('to_review')
      setRecurringOnly(false)
      setTransactionTypeFilter(null)
      setResolutionFilter(null)
      setPage(1)
    }
  }, [sessionRowReviewCount])

  // Soft status transitions inside the review surface (needs_input ↔ ready).
  useEffect(() => {
    if (!REVIEW_STATUSES.has(session.status)) {
      setActiveRow(null)
      setData(null)
      hasLoadedRowsRef.current = false
      setDetailSidebarOpen(false)
      return
    }
    setShowSetup(setupRequired)
  }, [session.status, setShowSetup, setupRequired])

  useEffect(() => {
    setCurrentVersion(session.version)
  }, [session.version])

  useEffect(() => {
    setQuestionAnswers(session.mapping?.answers ?? {})
    setMappingEdits({})
    if (setupRequired) setShowSetup(true)
  }, [
    actionableQuestions.length,
    mappingConfirmed,
    session.mapping?.answers,
    session.status,
    session.version,
    setShowSetup,
    setupRequired,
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

  const activeResolutionRunId =
    resolutionRun && ['queued', 'working'].includes(resolutionRun.status) ? resolutionRun.id : null

  useEffect(() => {
    if (!activeResolutionRunId) return
    const controller = new AbortController()
    let timeout: number | undefined
    const poll = async () => {
      try {
        const latest = await getCsvReviewResolution(
          session.id,
          activeResolutionRunId,
          controller.signal
        )
        if (controller.signal.aborted || resolutionRunRef.current?.id !== activeResolutionRunId) {
          return
        }
        resolutionRunRef.current = latest
        setResolutionRun(latest)
        patchResolutionRows(latest)
        if (latest.status === 'ready') {
          const readyRowIds = new Set(
            Object.entries(latest.row_statuses)
              .filter(([, status]) => status === 'ready')
              .map(([rowId]) => rowId)
          )
          const readyFixCount = latest.items.filter(
            (item) => item.status === 'resolved' && readyRowIds.has(item.row_id)
          ).length
          const needsUserCount = Object.values(latest.row_statuses).filter(
            (status) => status === 'needs_user'
          ).length
          setActionAnnouncement(
            readyFixCount > 0
              ? `AI prepared ${readyFixCount.toLocaleString()} ${readyFixCount === 1 ? 'fix' : 'fixes'} for ${readyRowIds.size.toLocaleString()} ${readyRowIds.size === 1 ? 'row' : 'rows'}.${needsUserCount > 0 ? ` ${needsUserCount.toLocaleString()} ${needsUserCount === 1 ? 'row still needs' : 'rows still need'} your input.` : ''}`
              : 'AI found no safe fixes in the selected rows.'
          )
          if (readyFixCount === 0) {
            setCheckedRowIds(new Set())
          }
          requestRowsRefresh({ silent: true })
        } else if (latest.status === 'failed') {
          setRequestError(latest.error || 'AI could not resolve the selected reviews')
          setCheckedRowIds(new Set())
        } else {
          timeout = window.setTimeout(poll, 1000)
        }
      } catch (error: unknown) {
        if (!controller.signal.aborted) {
          setRequestError(error instanceof Error ? error.message : 'Unable to check AI progress')
          timeout = window.setTimeout(poll, 1000)
        }
      }
    }
    void poll()
    return () => {
      controller.abort()
      if (timeout !== undefined) window.clearTimeout(timeout)
    }
  }, [activeResolutionRunId, patchResolutionRows, requestRowsRefresh, session.id])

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

  const synchronizeAfterConflict = async (error: unknown): Promise<boolean> => {
    if (csvImportConflictVersion(error) === null) return false
    try {
      const latest = await getCsvImport(session.id)
      setCurrentVersion(latest.version)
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
    if (checkedRowIds.size === 0 || resolverWorking || bulkPending || pendingRowId || refreshing) {
      return
    }
    if (checkedRowIds.size > MAX_AI_RESOLUTION_ROWS) {
      setRequestError(
        `Select at most ${MAX_AI_RESOLUTION_ROWS.toLocaleString()} rows for Intelligence Resolve.`
      )
      return
    }
    const rowIds = [...checkedRowIds]
    const requestEpoch = ++resolutionRequestEpochRef.current
    setResolverPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const run = await startCsvReviewResolution(session.id, {
        version: currentVersion,
        row_ids: rowIds,
      })
      if (requestEpoch !== resolutionRequestEpochRef.current) return
      resolutionRunRef.current = run
      setResolutionRun(run)
      patchResolutionRows(run)
      setActionAnnouncement(
        `${run.model || run.provider || 'AI'} is resolving ${rowIds.length.toLocaleString()} selected ${rowIds.length === 1 ? 'row' : 'rows'}.`
      )
      if (run.status === 'ready') requestRowsRefresh({ silent: true })
    } catch (error: unknown) {
      if (requestEpoch !== resolutionRequestEpochRef.current) return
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
        setResolutionRun(null)
        requestRowsRefresh({ silent: true })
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
      const run =
        resolutionRun?.id === runId
          ? resolutionRun
          : await getCsvReviewResolution(session.id, runId)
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
        setResolutionRun(null)
        requestRowsRefresh({ silent: true })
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
              return {
                ...current,
                row_statuses: {
                  ...current.row_statuses,
                  [rejected.row_id]: 'needs_user',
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
          ai_resolution_status: 'needs_user',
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

  const handleBulkTransactionType = async (transactionType: CsvImportRowTransactionType) => {
    if (checkedRowIds.size === 0 || bulkPending || pendingRowId || refreshing || !data) return
    const rowIds = [...checkedRowIds]
    const targetIds = new Set(rowIds)
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      let version = currentVersion
      let updatedSession: CsvImportSession | null = null
      for (const rowId of rowIds) {
        updatedSession = await updateCsvImportRow(session.id, rowId, {
          version,
          transaction_type: transactionType,
        })
        version = updatedSession.version
      }
      setCurrentVersion(version)
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                targetIds.has(row.id)
                  ? withoutFieldIssues({ ...row, transaction_type: transactionType }, 'direction')
                  : row
              ),
            }
          : current
      )
      setActiveRow((current) =>
        current && targetIds.has(current.id)
          ? withoutFieldIssues({ ...current, transaction_type: transactionType }, 'direction')
          : current
      )
      setCheckedRowIds(new Set())
      requestRowsRefresh({ silent: true })
      if (updatedSession) onSessionChange(updatedSession)
      setActionAnnouncement(
        `${rowIds.length.toLocaleString()} ${rowIds.length === 1 ? 'row' : 'rows'} set to ${transactionType}.`
      )
    } catch (error: unknown) {
      requestRowsRefresh({ silent: true })
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(
          error instanceof Error ? error.message : 'Unable to update transaction type'
        )
      }
    } finally {
      setBulkPending(false)
    }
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

  const handleRecurringReview = async (
    candidateId: string,
    classification: CsvImportRecurringClassification,
    details: CsvImportRecurringDetails,
    confirmedFields: CsvImportRecurringReviewField[]
  ) => {
    if (pendingRecurringCandidateId) return
    setPendingRecurringCandidateId(candidateId)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await reviewCsvImportRecurringCandidate(session.id, candidateId, {
        version: currentVersion,
        classification,
        details: classification === 'not_recurring' ? {} : details,
        confirmed_fields: confirmedFields,
      })
      setCurrentVersion(updatedSession.version)
      const updatedCandidate = updatedSession.recurring_candidates?.find(
        (candidate) => candidate.id === candidateId
      )
      if (updatedCandidate) {
        setActiveRow((current) =>
          current?.recurring?.id === candidateId
            ? { ...current, recurring: updatedCandidate }
            : current
        )
      }
      requestRowsRefresh({ silent: true })
      onSessionChange(updatedSession)
      setActionAnnouncement(
        updatedCandidate?.review_status === 'confirmed' && classification === 'not_recurring'
          ? 'Recurring candidate dismissed.'
          : updatedCandidate?.review_status === 'confirmed'
            ? `Recurring candidate confirmed as ${classification}.`
            : 'Recurring review updated.'
      )
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to save recurring review')
      }
    } finally {
      setPendingRecurringCandidateId(null)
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
  const reviewViewControls = (
    <div className="electron-no-drag flex items-center gap-2">
      {refreshing ? <output className="text-[10px] text-zinc-400">Updating rows…</output> : null}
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
  )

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
          onMappingChange={setMappingEdits}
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
          <div className="shrink-0 px-6 pb-3 pt-3 lg:px-8">
            <div className="space-y-1.5">
              <ReviewFilterGroup label="Rows" ariaLabel="Row filter">
                {(
                  [
                    {
                      value: 'to_review' as const,
                      label: 'To review',
                      count: pendingCount,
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
                  ] as const
                ).map((option) => (
                  <VestryFilterPill
                    key={option.value}
                    label={option.label}
                    count={option.count}
                    selected={rowFilter === option.value}
                    onClick={() => {
                      setRowFilter(option.value)
                      setResolutionFilter(null)
                      setPage(1)
                    }}
                    icon={
                      option.icon ? (
                        <HugeiconsIcon
                          icon={option.icon}
                          size={13}
                          strokeWidth={1.8}
                          className={cn('shrink-0', option.iconClassName)}
                          aria-hidden
                        />
                      ) : undefined
                    }
                  />
                ))}
              </ReviewFilterGroup>

              <ReviewFilterGroup label="Decision" ariaLabel="Decision filter">
                {(
                  [
                    {
                      value: 'include' as const,
                      label: 'Included',
                      count: session.counts.included,
                      icon: Tick02Icon,
                    },
                    {
                      value: 'exclude' as const,
                      label: 'Excluded',
                      count: session.counts.excluded,
                      icon: MinusSignIcon,
                    },
                  ] as const
                ).map((option) => (
                  <VestryFilterPill
                    key={option.value}
                    label={option.label}
                    count={option.count}
                    selected={rowFilter === option.value}
                    onClick={() => {
                      setRowFilter(option.value)
                      setResolutionFilter(null)
                      setPage(1)
                    }}
                    icon={
                      <HugeiconsIcon
                        icon={option.icon}
                        size={13}
                        strokeWidth={1.8}
                        className="shrink-0 text-zinc-500"
                        aria-hidden
                      />
                    }
                  />
                ))}
              </ReviewFilterGroup>

              <ReviewFilterGroup label="Type" ariaLabel="Transaction type filter">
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
                    <VestryFilterPill
                      key={option.value}
                      label={option.label}
                      count={count}
                      selected={selected}
                      onClick={() => {
                        setTransactionTypeFilter((current) =>
                          current === option.value ? null : option.value
                        )
                        setPage(1)
                      }}
                      icon={
                        <HugeiconsIcon
                          icon={option.icon}
                          size={13}
                          strokeWidth={1.8}
                          className="shrink-0 text-zinc-500"
                          aria-hidden
                        />
                      }
                    />
                  )
                })}
              </ReviewFilterGroup>

              <ReviewFilterGroup label="Intelligence" ariaLabel="Intelligence filter">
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
                      value: 'applied' as const,
                      label: 'Applied',
                      icon: GitMergeIcon,
                      iconClassName: 'text-violet-500',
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
                    <VestryFilterPill
                      key={option.value}
                      label={option.label}
                      count={count}
                      selected={selected}
                      onClick={() => {
                        setResolutionFilter((current) =>
                          current === option.value ? null : option.value
                        )
                        setCheckedRowIds(new Set())
                        setRequestedBulkView(null)
                        setPage(1)
                      }}
                      icon={
                        <HugeiconsIcon
                          icon={option.icon}
                          size={option.iconSize}
                          strokeWidth={option.iconStroke}
                          className={cn('shrink-0', option.iconClassName)}
                          aria-hidden
                        />
                      }
                    />
                  )
                })}
                <span aria-hidden className="mx-0.5 h-4 w-px self-center bg-zinc-200" />
                <VestryFilterPill
                  label="Recurring"
                  count={recurringCandidateCount}
                  selected={recurringOnly}
                  onClick={() => {
                    setRecurringOnly((current) => !current)
                    setResolutionFilter(null)
                    setCheckedRowIds(new Set())
                    setRequestedBulkView(null)
                    setPage(1)
                  }}
                  icon={
                    <HugeiconsIcon
                      icon={RepeatIcon}
                      size={13}
                      strokeWidth={1.7}
                      className="shrink-0 text-zinc-500"
                      aria-hidden
                    />
                  }
                />
              </ReviewFilterGroup>
            </div>
            {headerActionsContainer ? (
              createPortal(reviewViewControls, headerActionsContainer)
            ) : (
              <div className="mt-2 flex justify-end">{reviewViewControls}</div>
            )}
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
                      proposedAccountOptions={proposedAccountOptions}
                      categoryOptions={detailCategoryOptions}
                      showRecurringRuns={recurringOnly || rowFilter === 'to_review'}
                      activeRowId={selectedRowId}
                      selectedIds={checkedRowIds}
                      dimmedRowIds={dimmedRowIds}
                      refreshing={refreshing}
                      onActivate={activateRow}
                      onUpdateDescription={handleDescriptionUpdate}
                      onAssignEntity={handleRowAssignment}
                      onUpdateTransactionType={(rowId, transactionType) =>
                        void handleTransactionTypeUpdate(rowId, transactionType)
                      }
                      onToggleSelect={toggleCheckedRow}
                      onToggleSelectAll={toggleCheckedAll}
                      buttonRefs={queueButtonRefs}
                    />
                  ) : null}
                </div>
                <CsvImportReviewBulkBar
                  selectedCount={checkedRowIds.size}
                  busy={bulkPending || Boolean(pendingRowId) || refreshing || resolverWorking}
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
                  onAssignType={(transactionType) =>
                    void handleBulkTransactionType(transactionType)
                  }
                  onInclude={() => void handleBulkDecision('include')}
                  onExclude={() => void handleBulkDecision('exclude')}
                  onNotDuplicate={() => void handleBulkDuplicateDecision('not_duplicate')}
                  onSkipDuplicates={() => void handleBulkDuplicateDecision('confirmed_duplicate')}
                  requestedView={requestedBulkView}
                  onRequestedViewHandled={() => setRequestedBulkView(null)}
                  proposedAccountOptions={proposedAccountOptions}
                  proposedCategoryOptions={proposedCategoryOptions}
                />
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
                        {recurringOnly ? 'series' : data.total === 1 ? 'row' : 'rows'}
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
                      recurringPending={pendingRecurringCandidateId === selectedRow.recurring?.id}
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
                      onReviewRecurring={handleRecurringReview}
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
