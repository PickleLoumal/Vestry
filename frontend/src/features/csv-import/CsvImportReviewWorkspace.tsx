import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import {
  CategoryTreeChildConnector,
  CategoryTreeMarker,
} from '@/components/common/CategoryTreeBranch'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { useCategories } from '@/features/categories/hooks'
import type { CategoryRecord } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import { ApiError } from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import {
  Alert02Icon,
  AlertCircleIcon,
  Calendar03Icon,
  Cancel01Icon,
  ChartHistogramIcon,
  CheckmarkCircle02Icon,
  LayoutAlignLeftIcon,
  LayoutAlignRightIcon,
  MinusSignIcon,
  PlusSignIcon,
  Search01Icon,
  Tag01Icon,
  Tick02Icon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDown01Icon,
  ArrowRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import { defaultColorForName } from '@/features/categories/categoryTree'
import { motion, useReducedMotion } from 'framer-motion'
import {
  forwardRef,
  type ButtonHTMLAttributes,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { CsvImportAccountsConfirm } from './CsvImportAccountsConfirm'
import { CsvImportCategoriesConfirm } from './CsvImportCategoriesConfirm'
import { CsvImportJourney } from './CsvImportJourney'
import { CsvImportReviewBulkBar } from './CsvImportReviewBulkBar'
import { CsvImportReviewQueue } from './CsvImportReviewQueue'
import { RowStatusRing } from './RowStatusRing'
import { entityCanCommit, includeBlockers } from './rowReadiness'
import {
  approveCsvImport,
  approveCsvImportProposalGroup,
  assignCsvImportRows,
  confirmCsvImportAccounts,
  confirmCsvImportCategories,
  getCsvImport,
  getCsvImportProposalGroup,
  getCsvImportRows,
  reanalyzeCsvImport,
  rejectCsvImportProposalGroup,
  retryCsvImport,
  updateCsvImportMapping,
  updateCsvImportRow,
  listCsvImportAccountOptions,
  updateCsvImportRowCurrency,
  updateCsvImportRowDecisions,
  updateCsvImportRowSettlement,
} from './api'
import type {
  CsvImportAccountConfirmation,
  CsvImportAssignmentOption,
  CsvImportCanonicalField,
  CsvImportCategoryTreeNode,
  CsvImportEntityMatch,
  CsvImportMapping,
  CsvImportQuestion,
  CsvImportRow,
  CsvImportRowDecision,
  CsvImportRowsResponse,
  CsvImportSession,
} from './types'

const DEFAULT_PAGE_SIZE = 50
const CURRENCY_CODES = currencyCodes as string[]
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
  setupOpen?: boolean
  onSetupOpenChange?: (open: boolean) => void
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

function DetailAccountPill({ entity }: { entity: NonNullable<CsvImportRow['account']> }) {
  const accountName = entity.name.trim()
  if (!accountName) return null

  return (
    <AccountCardPill
      value={accountName}
      accountName={accountName}
      variant="account"
      size="sm"
      className="max-w-full bg-transparent"
      textClassName="max-w-[16rem] text-zinc-900"
    />
  )
}

function rowTitle(row: CsvImportRow): string {
  return row.description?.trim() || `Row ${row.row_number}`
}

function rowReasons(row: CsvImportRow): string[] {
  const reasons = [...row.issues]
  if (reasons.length === 0 && row.duplicate_status !== 'none') {
    reasons.push(
      row.duplicate_status === 'exact'
        ? 'This row matches an existing transaction.'
        : 'This row may match an existing transaction.'
    )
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

function userFacingImportFailure(error?: string | null): string {
  if (!error) return 'This import could not continue.'
  if (isCrossCurrencySettlementFailure(error)) {
    return 'Retry analysis to identify the affected transfers. Then map the actual received amount or executed FX rate in Mapping, or exclude those rows.'
  }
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

function DetailPropertyRow({
  icon,
  label,
  children,
}: {
  icon: ReactNode
  label: string
  children: ReactNode
}) {
  return (
    <div className="flex min-h-9 items-center gap-1.5 rounded-md text-[13px] text-zinc-700">
      <span className="grid size-4 shrink-0 place-items-center text-zinc-400" aria-hidden>
        {icon}
      </span>
      <dt className="sr-only">{label}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  )
}

function AddValuePill({
  label,
  disabled,
  onClick,
  ariaLabel,
}: {
  label: string
  disabled?: boolean
  onClick: () => void
  ariaLabel?: string
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      aria-label={ariaLabel ?? label}
      className="inline-flex h-6 items-center gap-1.5 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] font-medium text-zinc-500 transition-[background-color,border-color,color,transform] hover:border-zinc-400 hover:text-zinc-800 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40"
    >
      <HugeiconsIcon icon={PlusSignIcon} size={11} strokeWidth={1.9} aria-hidden />
      <span className="truncate">{label}</span>
    </button>
  )
}

/** Dashed + pill used as CategoryPicker / account-picker trigger (needs ref for PopoverTrigger). */
const DashedAddPill = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { label: string }
>(({ label, className, ...props }, ref) => (
  <button
    ref={ref}
    type="button"
    {...props}
    className={cn(
      'inline-flex h-6 items-center gap-1.5 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] font-medium text-zinc-500 transition-[background-color,border-color,color,transform] hover:border-zinc-400 hover:text-zinc-800 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40',
      className
    )}
  >
    <HugeiconsIcon icon={PlusSignIcon} size={11} strokeWidth={1.9} aria-hidden />
    <span className="truncate">{label}</span>
  </button>
))
DashedAddPill.displayName = 'DashedAddPill'

/** Account picker for a single row — category uses the shared CategoryPicker instead. */
function InlineAccountPickerPill({
  label,
  ariaLabel,
  disabled,
  proposedOptions = [],
  onSelect,
}: {
  label: string
  ariaLabel?: string
  disabled?: boolean
  proposedOptions?: CsvImportAssignmentOption[]
  onSelect: (option: CsvImportAssignmentOption) => void
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [options, setOptions] = useState<CsvImportAssignmentOption[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    setOptions((current) => {
      if (current !== null) return current
      setLoading(true)
      setError(null)
      void listCsvImportAccountOptions()
        .then((next) => setOptions(next))
        .catch((err: unknown) =>
          setError(err instanceof Error ? err.message : 'Could not load options')
        )
        .finally(() => setLoading(false))
      return current
    })
  }, [])

  const merged = useMemo(() => {
    const existing = options ?? []
    const existingKeys = new Set(
      existing.map((option) => `${option.path ?? option.name}`.toLocaleLowerCase())
    )
    return [
      ...existing,
      ...proposedOptions.filter(
        (option) => !existingKeys.has(`${option.path ?? option.name}`.toLocaleLowerCase())
      ),
    ]
  }, [options, proposedOptions])

  const filtered = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase()
    if (!normalized) return merged
    return merged.filter((option) =>
      `${option.name} ${option.path ?? ''}`.toLocaleLowerCase().includes(normalized)
    )
  }, [merged, query])

  const handleOpenChange = (next: boolean) => {
    setOpen(next)
    if (next) load()
    else setQuery('')
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <DashedAddPill label={label} aria-label={ariaLabel ?? label} disabled={disabled} />
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="start"
        sideOffset={6}
        className="w-[300px] rounded-2xl border-black/[0.08] bg-white p-2 shadow-[0_18px_54px_-18px_rgba(0,0,0,0.35)]"
      >
        <label className="flex h-10 items-center gap-2 border-b border-zinc-100 px-2 text-zinc-400">
          <HugeiconsIcon icon={Search01Icon} size={14} strokeWidth={1.6} aria-hidden />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search accounts…"
            className="h-full min-w-0 flex-1 border-0 bg-transparent p-0 text-[13px] text-zinc-800 outline-none placeholder:text-zinc-400 focus:ring-0"
          />
        </label>
        <div className="max-h-72 overflow-y-auto pt-1">
          {loading ? (
            <p className="px-2 py-8 text-center text-[12px] text-zinc-400">Loading…</p>
          ) : error ? (
            <p className="px-2 py-8 text-center text-[12px] text-zinc-500">{error}</p>
          ) : filtered.length === 0 ? (
            <p className="px-4 py-8 text-center text-[12px] text-zinc-500">No accounts found</p>
          ) : (
            filtered.map((option) => (
              <button
                key={option.id}
                type="button"
                onClick={() => {
                  setOpen(false)
                  setQuery('')
                  onSelect(option)
                }}
                className="flex min-h-10 w-full items-center gap-2 rounded-[10px] px-2 py-2 text-left transition-colors hover:bg-zinc-50"
              >
                <HugeiconsIcon
                  icon={WalletCardsIcon}
                  size={14}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-400"
                  aria-hidden
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12px] text-zinc-700">{option.name}</span>
                  {option.path && option.path !== option.name ? (
                    <span className="block truncate text-[10px] text-zinc-400">{option.path}</span>
                  ) : null}
                </span>
                {option.proposal_key ? (
                  <span className="shrink-0 rounded-full border border-dashed border-zinc-300 px-1.5 py-px text-[10px] text-zinc-500">
                    New
                  </span>
                ) : null}
              </button>
            ))
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

function proposalAssignmentOptions(
  matches: CsvImportEntityMatch[]
): CsvImportAssignmentOption[] {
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

function CategoryTreePreview({
  category,
  leafSlot,
}: {
  category: NonNullable<CsvImportRow['category']>
  /** Replaces the leaf node (e.g. a picker pill) and treats the whole path as the parent chain. */
  leafSlot?: ReactNode
}) {
  const path = category.path?.length ? category.path : [category.name]
  const leaf = path.at(-1) || category.name
  const parents = leafSlot ? path : path.slice(0, -1)
  const parent = parents.length ? parents.join(' / ') : null

  const leafRow = leafSlot ?? (
    <>
      <span className="flex size-4 shrink-0 items-center justify-center">
        <CategoryTreeMarker color={defaultColorForName(leaf)} />
      </span>
      <span className="min-w-0 truncate font-medium text-zinc-900">{leaf}</span>
    </>
  )

  if (!parent) {
    return (
      <div className="flex min-h-7 items-center gap-2 px-1 text-[13px] text-zinc-700">
        {leafRow}
      </div>
    )
  }

  return (
    <div className="px-1">
      <div className="flex min-h-7 items-center gap-2 text-[13px] text-zinc-700">
        <span className="flex size-4 shrink-0 items-center justify-center">
          <CategoryTreeMarker color={defaultColorForName(parent)} group />
        </span>
        <span className="min-w-0 truncate font-medium text-zinc-900">{parent}</span>
      </div>
      <div className="relative flex min-h-7 items-center gap-2 pl-[26px] text-[13px] text-zinc-700">
        <CategoryTreeChildConnector
          isLast
          showEndMask={false}
          connectorClassName="left-[7.5px] top-1/2 h-3 w-2 -translate-y-full rounded-bl-[8px]"
        />
        {leafRow}
      </div>
    </div>
  )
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

function RowDetail({
  row,
  pending,
  reduceMotion,
  accountMatches,
  categoryOptions,
  onDecision,
  onEditEntity,
  onAssignEntity,
  proposedAccountOptions = [],
  onUpdateCurrency,
  onUpdateSettlement,
}: {
  row: CsvImportRow
  pending: boolean
  reduceMotion: boolean
  accountMatches: CsvImportEntityMatch[]
  categoryOptions: CategoryRecord[]
  onDecision: (decision: 'include' | 'exclude') => void
  onEditEntity: (field: 'account' | 'category') => void
  onAssignEntity: (field: 'account' | 'category', option: CsvImportAssignmentOption) => void
  proposedAccountOptions?: CsvImportAssignmentOption[]
  onUpdateCurrency: (currency: string) => void
  onUpdateSettlement: (amount: number, currency: string) => void
}) {
  const [settlementEditing, setSettlementEditing] = useState(false)
  const [settlementAmount, setSettlementAmount] = useState('')
  const [settlementCurrency, setSettlementCurrency] = useState('')
  const [currencyPrefillDismissed, setCurrencyPrefillDismissed] = useState(false)
  useEffect(() => {
    setSettlementEditing(false)
    setSettlementAmount('')
    setSettlementCurrency('')
    setCurrencyPrefillDismissed(false)
  }, [row.id])
  const percent = confidencePercent(row.confidence)
  const blockers = includeBlockers(row, accountMatches)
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
  const reviewText = [...reasons, ...blockers].join(' ').toLocaleLowerCase()
  const needsRowCurrency =
    !row.currency ||
    (reviewText.includes('currency') &&
      !reviewText.includes('settled') &&
      !reviewText.includes('received'))
  const accountResolved = entityCanCommit(row.account, accountMatches)
  const counterAccountResolved = entityCanCommit(row.counter_account, accountMatches)
  const categoryResolved = Boolean(row.category)
  const openSettlementEditor = () => {
    setSettlementCurrency(row.settled_currency ?? row.currency ?? '')
    setSettlementAmount(
      row.settled_amount !== null && row.settled_amount !== undefined
        ? String(Math.abs(row.settled_amount))
        : ''
    )
    setSettlementEditing(true)
  }
  const currencyControl =
    row.currency && !currencyPrefillDismissed ? (
      <PrefillPill
        confirmLabel={`Confirm currency ${row.currency} for row ${row.row_number}`}
        dismissLabel={`Clear suggested currency for row ${row.row_number}`}
        disabled={pending}
        onConfirm={() => {
          if (row.currency) onUpdateCurrency(row.currency)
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
        dashed
        ariaLabel={`Currency for row ${row.row_number}`}
        onValueChange={onUpdateCurrency}
      />
    )
  return (
    <motion.div
      key={row.id}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: reduceMotion ? 0 : 0.16, ease: [0.2, 0, 0, 1] }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto px-6 pb-24 pt-6 lg:px-8">
        <div
          data-testid="csv-row-detail-summary"
          className="flex items-start justify-between gap-4 pb-7"
        >
          <div className="flex min-w-0 items-center gap-2">
            <span className="shrink-0">
              <ConfidenceMeter
                level={confidenceLevel(row.confidence)}
                percent={percent}
                showPercent={false}
                title={`${percent}% confidence`}
                aria-label={`${percent}% confidence`}
              />
            </span>
            <h2 className="min-w-0 text-pretty break-words text-[15px] font-medium leading-5 tracking-[-0.015em] text-zinc-950 [overflow-wrap:anywhere]">
              {rowTitle(row)}
            </h2>
          </div>
          <RowStatusRing row={row} accountMatches={accountMatches} className="mt-0.5 shrink-0" />
        </div>

        <section aria-labelledby="csv-row-properties-title">
          <h3 id="csv-row-properties-title" className="mb-2 text-[12px] font-medium text-zinc-500">
            Properties
          </h3>
          <dl className="space-y-0.5">
            <DetailPropertyRow
              label={transfer ? 'Amounts' : 'Amount'}
              icon={<HugeiconsIcon icon={ChartHistogramIcon} size={14} strokeWidth={1.7} />}
            >
              {transfer ? (
                <span className="flex min-w-0 items-center gap-2 tabular-nums">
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
                    icon={ArrowRight01Icon}
                    size={12}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                  <span className="min-w-0">
                    {row.settled_amount !== null &&
                    row.settled_amount !== undefined &&
                    row.settled_currency ? (
                      <MoneyParts
                        amount={Math.abs(row.settled_amount)}
                        currency={row.settled_currency}
                        options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                      />
                    ) : settlementEditing ? (
                      <span className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min="0"
                          step="any"
                          value={settlementAmount}
                          disabled={pending}
                          onChange={(event) => setSettlementAmount(event.target.value)}
                          aria-label={`Received amount for row ${row.row_number}`}
                          placeholder="Amount"
                          className="h-6 w-24 rounded-full border border-dashed border-zinc-300 bg-white px-2.5 text-[12px] text-zinc-700 outline-none focus-visible:border-solid focus-visible:ring-2 focus-visible:ring-zinc-200"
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
                          dashed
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
                          disabled={
                            pending ||
                            !settlementCurrency ||
                            !Number.isFinite(Number(settlementAmount)) ||
                            Number(settlementAmount) <= 0
                          }
                          onClick={() => {
                            onUpdateSettlement(Number(settlementAmount), settlementCurrency)
                            setSettlementEditing(false)
                          }}
                          className="h-6 rounded-full bg-zinc-900 px-2.5 text-[12px] font-medium text-white transition-[background-color,transform] hover:bg-zinc-700 active:scale-[0.96] disabled:pointer-events-none disabled:opacity-40"
                        >
                          Save
                        </button>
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
                </span>
              ) : row.amount !== null && row.amount !== undefined ? (
                needsRowCurrency ? (
                  <span className="flex min-w-0 items-center gap-2 tabular-nums">
                    <span className="truncate">
                      {row.amount.toLocaleString('en-US', {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </span>
                    {currencyControl}
                  </span>
                ) : row.currency ? (
                  <MoneyParts
                    amount={row.amount}
                    currency={row.currency}
                    options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  />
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
                <span className="flex min-w-0 items-center gap-2">
                  {accountResolved && row.account ? (
                    <DetailAccountPill entity={row.account} />
                  ) : (
                    <AddValuePill
                      label={row.account ? entityName(row.account) : 'Add account'}
                      ariaLabel={`Set source account for row ${row.row_number}`}
                      disabled={pending}
                      onClick={() => onEditEntity('account')}
                    />
                  )}
                  <HugeiconsIcon
                    icon={ArrowRight01Icon}
                    size={12}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                  {counterAccountResolved && row.counter_account ? (
                    <DetailAccountPill entity={row.counter_account} />
                  ) : (
                    <AddValuePill
                      label={
                        row.counter_account ? entityName(row.counter_account) : 'Add account'
                      }
                      ariaLabel={`Set destination account for row ${row.row_number}`}
                      disabled={pending}
                      onClick={() => onEditEntity('account')}
                    />
                  )}
                </span>
              ) : accountResolved && row.account ? (
                <DetailAccountPill entity={row.account} />
              ) : (
                <InlineAccountPickerPill
                  label={row.account ? entityName(row.account) : 'Add account'}
                  ariaLabel={`Set account for row ${row.row_number}`}
                  disabled={pending}
                  proposedOptions={proposedAccountOptions}
                  onSelect={(option) => onAssignEntity('account', option)}
                />
              )}
            </DetailPropertyRow>
            <DetailPropertyRow
              label="Classification"
              icon={<HugeiconsIcon icon={Tag01Icon} size={14} strokeWidth={1.7} />}
            >
              {classification}
            </DetailPropertyRow>
          </dl>
        </section>

        {!transfer ? (
          <section className="mt-8" aria-labelledby="csv-row-category-title">
            <h3 id="csv-row-category-title" className="mb-2 text-[12px] font-medium text-zinc-500">
              Category
            </h3>
            {categoryResolved && row.category ? (
              <CategoryTreePreview
                category={row.category}
                leafSlot={
                  (row.category.path?.length ?? 1) <= 1 ? (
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
                          label="Add subcategory"
                          aria-label={`Choose a subcategory for row ${row.row_number}`}
                          disabled={pending}
                        />
                      }
                    />
                  ) : undefined
                }
              />
            ) : (
              <div className="px-1">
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
              </div>
            )}
          </section>
        ) : null}

        {reasons.length > 0 || blockers.length > 0 ? (
          <section className="mt-8" aria-labelledby="csv-row-review-title">
            <h3 id="csv-row-review-title" className="mb-2 text-[12px] font-medium text-zinc-500">
              Review
            </h3>
            <ul className="space-y-1">
              {reasons.map((reason) => (
                <li
                  key={reason}
                  className="flex min-h-10 items-start gap-2.5 rounded-md px-1 text-[13px] leading-5 text-zinc-600"
                >
                  <HugeiconsIcon
                    icon={AlertCircleIcon}
                    size={14}
                    strokeWidth={1.7}
                    className="mt-3 shrink-0 text-zinc-400"
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1 py-2.5 text-pretty">{reason}</span>
                </li>
              ))}
              {blockers.length > 0 ? (
                <li className="flex min-h-10 items-start gap-2.5 rounded-md px-1 text-[13px] leading-5 text-zinc-600">
                  <HugeiconsIcon
                    icon={Alert02Icon}
                    size={14}
                    strokeWidth={1.7}
                    className="mt-3 shrink-0 text-amber-600"
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1 py-2.5 text-pretty">
                    Include needs {blockers.join(', ')}.
                  </span>
                </li>
              ) : null}
            </ul>
          </section>
        ) : null}

        <section className="mt-8" aria-labelledby="csv-row-actions-title">
          <h3 id="csv-row-actions-title" className="mb-2 text-[12px] font-medium text-zinc-500">
            Actions
          </h3>
          <fieldset aria-label="Row decision" className="space-y-0.5">
            <button
              type="button"
              aria-pressed={row.decision === 'exclude'}
              disabled={pending || row.decision === 'exclude'}
              onClick={() => onDecision('exclude')}
              className="flex min-h-10 w-full items-center gap-2.5 rounded-md px-1 text-left text-[13px] text-zinc-700 transition-[background-color,transform] hover:bg-zinc-50 active:scale-[0.96] disabled:opacity-40"
            >
              <span className="grid size-4 place-items-center text-zinc-400">
                <HugeiconsIcon icon={MinusSignIcon} size={14} strokeWidth={1.7} aria-hidden />
              </span>
              Exclude row
            </button>
            <button
              type="button"
              aria-pressed={row.decision === 'include'}
              disabled={pending || row.decision === 'include' || blockers.length > 0}
              onClick={() => onDecision('include')}
              className="flex min-h-10 w-full items-center gap-2.5 rounded-md px-1 text-left text-[13px] text-zinc-700 transition-[background-color,transform] hover:bg-zinc-50 active:scale-[0.96] disabled:opacity-40"
            >
              <span className="grid size-4 place-items-center text-zinc-400">
                <HugeiconsIcon icon={Tick02Icon} size={14} strokeWidth={1.7} aria-hidden />
              </span>
              Include row
            </button>
          </fieldset>
        </section>

        {(row.semantic?.related_row_numbers.length ?? 0) > 0 || row.duplicate_status !== 'none' ? (
          <section className="mt-8" aria-labelledby="csv-row-related-title">
            <h3 id="csv-row-related-title" className="mb-2 text-[12px] font-medium text-zinc-500">
              Related
            </h3>
            <div className="space-y-0.5">
              {row.semantic?.related_row_numbers.map((rowNumber) => (
                <div
                  key={rowNumber}
                  className="flex min-h-10 items-center gap-2.5 rounded-md px-1 text-[13px] text-zinc-700"
                >
                  <span className="grid size-4 shrink-0 place-items-center text-zinc-400">
                    <HugeiconsIcon
                      icon={ArrowRight01Icon}
                      size={14}
                      strokeWidth={1.7}
                      aria-hidden
                    />
                  </span>
                  <span className="tabular-nums">CSV row {rowNumber}</span>
                </div>
              ))}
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
                      return (
                        <div
                          key={match?.transaction_id ?? `duplicate-${index}`}
                          className="flex min-h-10 items-start gap-2.5 rounded-md px-1 py-2 text-[13px] text-zinc-700"
                        >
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
                          <span className="min-w-0">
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
                          </span>
                        </div>
                      )
                    }
                  )
                : null}
            </div>
          </section>
        ) : null}
      </div>
    </motion.div>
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
  const mappingColumns = Array.from(
    new Set([...rawHeaders, ...assignmentByHeader.keys()])
  )

  const hasSecondarySetup =
    answerableQuestions.length > 0 ||
    reviewOnlyQuestions.length > 0 ||
    (Boolean(session.mapping?.requires_historical_fx_input) && optionalFxFields.length > 0)
  const mappingColumnWidth = mappingColumns.length <= 5 ? 200 : mappingColumns.length <= 8 ? 168 : 148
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
                              const nextField = event.target.value as
                                | CsvImportCanonicalField
                                | ''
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
                          className={cn(
                            'h-6 w-px',
                            assigned ? 'bg-zinc-300' : 'bg-zinc-100'
                          )}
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
            {[
              ['Included', session.counts.included],
              ['Excluded', session.counts.excluded],
              ['Duplicates', session.counts.duplicates],
              ['Exceptions', session.counts.exceptions],
            ].map(([label, value]) => (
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
        <Button type="button" size="sm" disabled={pending || !previewReady} onClick={onApprove}>
          {pending ? 'Submitting…' : `Import ${transactionLabel(session.counts.included)}`}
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
            {session.counts.included.toLocaleString()} ready to import
          </>
        ) : session.counts.included <= 0 && session.status === 'ready' ? (
          'No rows included yet'
        ) : (
          <>
            <span className="size-1.5 rounded-full bg-amber-500" aria-hidden />
            {pendingCount.toLocaleString()} to review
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
  const total = Math.max(
    1,
    session.progress?.total ?? session.counts.included ?? session.counts.importable ?? 1
  )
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
  setupOpen,
  onSetupOpenChange,
}: CsvImportReviewWorkspaceProps) {
  const reduceMotion = Boolean(useReducedMotion())
  type RowFilter = 'to_review' | 'all' | 'include' | 'exclude'
  const initialRowFilter: RowFilter =
    session.status === 'needs_input' || (session.counts.to_review ?? 0) > 0
      ? 'to_review'
      : 'all'
  const [data, setData] = useState<CsvImportRowsResponse | null>(null)
  const [initialLoading, setInitialLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [page, setPage] = useState(1)
  const [rowFilter, setRowFilter] = useState<RowFilter>(initialRowFilter)
  const [selectedRowId, setSelectedRowId] = useState<string | null>(null)
  const [detailSidebarOpen, setDetailSidebarOpen] = useState(true)
  const [checkedRowIds, setCheckedRowIds] = useState<Set<string>>(() => new Set())
  const activateRow = useCallback((rowId: string) => {
    setSelectedRowId(rowId)
    setDetailSidebarOpen(true)
  }, [])
  const [requestedBulkView, setRequestedBulkView] = useState<'account' | 'category' | null>(null)
  const [currentVersion, setCurrentVersion] = useState(session.version)
  const [pendingRowId, setPendingRowId] = useState<string | null>(null)
  const [bulkPending, setBulkPending] = useState(false)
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
  const selectedRow = data?.items.find((row) => row.id === selectedRowId) ?? null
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
    session.counts.included > 0 &&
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

  useEffect(() => {
    setData(null)
    hasLoadedRowsRef.current = false
    setPage(1)
    setRowFilter(
      session.status === 'needs_input' || (session.counts.to_review ?? 0) > 0
        ? 'to_review'
        : 'all'
    )
    setSelectedRowId(null)
    setCheckedRowIds(new Set())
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
  }, [actionableQuestions.length, session.id, session.status, setShowSetup])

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
    if (!REVIEW_STATUSES.has(session.status)) return
    const controller = new AbortController()
    const firstLoad = !hasLoadedRowsRef.current
    if (firstLoad) setInitialLoading(true)
    else setRefreshing(true)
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
      },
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
  }, [rowFilter, page, pageSize, rowsRefreshNonce, session.id, session.status])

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
        const staysInFilter =
          rowFilter === 'all' ||
          rowFilter === nextDecision ||
          (rowFilter === 'to_review' && nextDecision !== 'exclude')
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

  const handleDescriptionUpdate = async (rowId: string, description: string): Promise<boolean> => {
    if (pendingRowId || refreshing || !data) return false
    const row = data.items.find((item) => item.id === rowId)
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
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((item) =>
                item.id === rowId ? { ...item, description } : item
              ),
            }
          : current
      )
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
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                row.id === rowId
                  ? {
                      ...row,
                      currency,
                      issues: row.issues.filter(
                        (issue) =>
                          !issue.toLocaleLowerCase().includes('confirm the currency') &&
                          !issue.toLocaleLowerCase().includes('three-letter currency')
                      ),
                    }
                  : row
              ),
            }
          : current
      )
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
    setPendingRowId(rowId)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await updateCsvImportRowSettlement(session.id, rowId, {
        version: currentVersion,
        settled_amount: settledAmount,
        settled_currency: settledCurrency,
      })
      setCurrentVersion(updatedSession.version)
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                row.id === rowId
                  ? {
                      ...row,
                      settled_amount: settledAmount,
                      settled_currency: settledCurrency,
                      issues: row.issues.filter((issue) => {
                        const normalized = issue.toLocaleLowerCase()
                        return (
                          !normalized.includes('received amount') &&
                          !normalized.includes('historical fx') &&
                          !normalized.includes('settled currency') &&
                          !normalized.includes('settled amount')
                        )
                      }),
                    }
                  : row
              ),
            }
          : current
      )
      onSessionChange(updatedSession)
      setActionAnnouncement(`Row received amount updated in ${settledCurrency}.`)
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : 'Unable to update received amount')
      }
    } finally {
      setPendingRowId(null)
    }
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

  const handleBulkDecision = async (nextDecision: 'include' | 'exclude') => {
    if (checkedRowIds.size === 0 || bulkPending || pendingRowId || refreshing || !data) return
    const selectedIds = [...checkedRowIds]
    const currentData = data
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await updateCsvImportRowDecisions(session.id, {
        version: currentVersion,
        decisions: selectedIds.map((rowId) => ({
          row_id: rowId,
          decision: nextDecision,
        })),
      })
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
      const activeStillVisible = selectedRowId
        ? items.some((item) => item.id === selectedRowId)
        : false
      const nextActiveId = activeStillVisible ? selectedRowId : (items[0]?.id ?? null)
      setData({
        ...currentData,
        page: Math.min(currentData.page, nextPages),
        items,
        total: nextTotal,
        pages: nextPages,
      })
      if (page > nextPages) setPage(nextPages)
      setSelectedRowId(nextActiveId)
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
    field: 'account' | 'category',
    option: CsvImportAssignmentOption
  ) => {
    if (rowIds.length === 0 || bulkPending || pendingRowId || refreshing || !data) return
    setBulkPending(true)
    setRequestError(null)
    setRequestNotice(null)
    try {
      const updatedSession = await assignCsvImportRows(session.id, {
        version: currentVersion,
        row_ids: rowIds,
        field,
        ...(option.proposal_key
          ? { proposal_key: option.proposal_key }
          : { entity_id: option.id }),
      })
      const entity = {
        id: option.proposal_key ? null : option.id,
        name: option.name,
        path:
          field === 'category'
            ? (option.path?.split(' / ').filter(Boolean) ?? [option.name])
            : undefined,
      }
      const targetIds = new Set(rowIds)
      setData((current) =>
        current
          ? {
              ...current,
              items: current.items.map((row) =>
                targetIds.has(row.id) ? { ...row, [field]: entity } : row
              ),
            }
          : current
      )
      setCurrentVersion(updatedSession.version)
      onSessionChange(updatedSession)
      setActionAnnouncement(
        `${rowIds.length.toLocaleString()} ${
          rowIds.length === 1 ? 'row' : 'rows'
        } assigned to ${option.name}.`
      )
    } catch (error: unknown) {
      if (!(await synchronizeAfterConflict(error))) {
        setRequestError(error instanceof Error ? error.message : `Unable to update ${field}`)
      }
    } finally {
      setBulkPending(false)
    }
  }

  const handleBulkAssignment = async (
    field: 'account' | 'category',
    option: CsvImportAssignmentOption
  ) => {
    if (checkedRowIds.size === 0) return
    await assignEntityToRows([...checkedRowIds], field, option)
    setCheckedRowIds(new Set())
  }

  const handleRowAssignment = (
    rowId: string,
    field: 'account' | 'category',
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
      setCurrentVersion(updatedSession.version)
      setRowsRefreshNonce((current) => current + 1)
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
      setRowsRefreshNonce((current) => current + 1)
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

  const displayedFailure = requestError || session.error
  const crossCurrencyFailure = isCrossCurrencySettlementFailure(displayedFailure)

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
              {userFacingImportFailure(displayedFailure)}
            </p>
            <Button
              type="button"
              size="sm"
              className="mt-5"
              disabled={retryPending}
              onClick={handleRetry}
            >
              {retryPending
                ? 'Retrying…'
                : crossCurrencyFailure
                  ? 'Review affected transfers'
                  : 'Retry analysis'}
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
            <div className="flex flex-wrap gap-2" role="group" aria-label="Row filter">
              {(
                [
                  {
                    value: 'to_review' as const,
                    label: 'To review',
                    count: session.counts.to_review ?? session.counts.exceptions,
                  },
                  {
                    value: 'all' as const,
                    label: 'All rows',
                    count: session.counts.total,
                  },
                  {
                    value: 'include' as const,
                    label: 'Included',
                    count: session.counts.included,
                  },
                  {
                    value: 'exclude' as const,
                    label: 'Excluded',
                    count: session.counts.excluded,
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
                      'h-7 gap-2 rounded-full border-[0.5px] border-black/[0.08] px-3 text-[12px] shadow-none',
                      selected
                        ? 'bg-zinc-100 text-zinc-950 hover:bg-zinc-100'
                        : 'bg-white text-zinc-700 hover:bg-zinc-50'
                    )}
                  >
                    <span>{option.label}</span>
                    <span className="text-[11px] text-zinc-500">
                      {option.count.toLocaleString()}
                    </span>
                  </Button>
                )
              })}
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
          {session.status === 'needs_input' && (session.counts.committed ?? 0) > 0 ? (
            <output className="block shrink-0 border-b border-zinc-100 px-6 py-2 text-xs tabular-nums text-zinc-600 lg:px-8">
              {`${(session.counts.committed ?? 0).toLocaleString()} transactions are already imported. Fix the flagged rows below, then approve again to import the rest.`}
            </output>
          ) : null}
          {data && data.items.length === 0 ? (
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
                  <p className="mt-3 text-sm font-medium text-zinc-800">No rows match this filter</p>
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
                  ) : data ? (
                    <CsvImportReviewQueue
                      data={data}
                      accountMatches={session.account_matches ?? []}
                      activeRowId={selectedRowId}
                      selectedIds={checkedRowIds}
                      refreshing={refreshing}
                      onActivate={activateRow}
                      onUpdateDescription={handleDescriptionUpdate}
                      onToggleSelect={toggleCheckedRow}
                      onToggleSelectAll={toggleCheckedAll}
                      buttonRefs={queueButtonRefs}
                    />
                  ) : null}
                </div>
                <CsvImportReviewBulkBar
                  selectedCount={checkedRowIds.size}
                  busy={bulkPending || Boolean(pendingRowId) || refreshing}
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
                        {data.total.toLocaleString()} {data.total === 1 ? 'row' : 'rows'}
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
                      pending={refreshing || pendingRowId === selectedRow.id}
                      reduceMotion={reduceMotion}
                      accountMatches={session.account_matches ?? []}
                      categoryOptions={detailCategoryOptions}
                      onDecision={handleDecision}
                      onEditEntity={(field) => {
                        setCheckedRowIds(new Set([selectedRow.id]))
                        setRequestedBulkView(field)
                      }}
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
                        <p className="mt-3 text-sm font-medium text-zinc-800">No row selected</p>
                      </div>
                    </div>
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
