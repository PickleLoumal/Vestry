import { AccountAssignmentPicker } from '@/components/accounts/AccountAssignmentPicker'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowLeftRightIcon } from '@/components/common/sharpArrowIcons'
import { CategoryPicker } from '@/components/transactions/CategoryPicker'
import {
  DashedAddPill,
  MetaFilledPill,
  MetaSuggestionPill,
} from '@/components/transactions/review-detail'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { CategorySelectionCheckbox } from '@/features/categories/CategorySelectionCheckbox'
import { defaultColorForName } from '@/features/categories/categoryTree'
import type { CategoryRecord } from '@/features/categories/types'
import { cn } from '@/lib/utils'
import {
  Alert02Icon,
  CheckmarkCircle02Icon,
  CircleIcon,
  GitMergeIcon,
  GitPullRequestClosedIcon,
  GitPullRequestCreateArrow,
  RepeatIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { LoaderCircle } from 'lucide-react'
import {
  type MutableRefObject,
  type ReactNode,
  memo,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import {
  CSV_IMPORT_TRANSACTION_TYPE_OPTIONS,
  CsvImportTransactionTypeSelect,
} from './CsvImportTransactionTypeSelect'
import {
  resolvedRowSuggestion,
  suggestedAccount,
  suggestedCategory,
  suggestedTransactionType,
} from './rowResolutionMeta'
import type {
  CsvImportAssignmentField,
  CsvImportAssignmentOption,
  CsvImportLedgerAccount,
  CsvImportRow,
  CsvImportRowTransactionType,
  CsvImportRowsResponse,
  CsvReviewResolutionItem,
} from './types'

const CSV_IMPORT_REVIEW_QUEUE_COLUMNS = [
  { minWidthRem: 2.5, flex: 0.35 },
  { minWidthRem: 1.75, flex: 0.25 },
  { minWidthRem: 10, flex: 2 },
  { minWidthRem: 9, flex: 1.65 },
  { minWidthRem: 7.5, flex: 0.9 },
  { minWidthRem: 7, flex: 0.8 },
  { minWidthRem: 9, flex: 1.15 },
] as const
const CSV_IMPORT_REVIEW_QUEUE_GAP_REM = 0.5
const CSV_IMPORT_REVIEW_QUEUE_GUTTER_REM = 2.5
const CSV_IMPORT_REVIEW_QUEUE_GRID_STYLE = {
  gridTemplateColumns: CSV_IMPORT_REVIEW_QUEUE_COLUMNS.map(
    ({ minWidthRem, flex }) => `minmax(${minWidthRem}rem, ${flex}fr)`
  ).join(' '),
} as const
const CSV_IMPORT_REVIEW_QUEUE_MIN_WIDTH_REM =
  CSV_IMPORT_REVIEW_QUEUE_COLUMNS.reduce((sum, { minWidthRem }) => sum + minWidthRem, 0) +
  CSV_IMPORT_REVIEW_QUEUE_GAP_REM * (CSV_IMPORT_REVIEW_QUEUE_COLUMNS.length - 1) +
  CSV_IMPORT_REVIEW_QUEUE_GUTTER_REM

const QueueAmountCell = memo(function QueueAmountCell({
  amount,
  currency,
}: {
  amount?: string | null
  currency?: string | null
}) {
  return (
    <div role="cell" className="relative z-[1] min-w-0 truncate whitespace-nowrap text-zinc-900">
      {amount !== null && amount !== undefined && currency ? (
        <MoneyParts
          amount={amount}
          currency={currency}
          options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
          className="text-zinc-900"
        />
      ) : (
        '—'
      )}
    </div>
  )
})

function rowTitle(row: CsvImportRow): string {
  return row.description?.trim() || `Row ${row.row_number}`
}

function assignedLedgerAccount(
  entity: CsvImportRow['account'],
  accountsById: Map<string, CsvImportLedgerAccount>,
  accountsByName: Map<string, CsvImportLedgerAccount>
): CsvImportLedgerAccount | null {
  if (entity?.id && accountsById.has(entity.id)) return accountsById.get(entity.id) ?? null
  const name = entity?.name?.trim().toLocaleLowerCase()
  return name ? (accountsByName.get(name) ?? null) : null
}

function counterpartAccountId(row: CsvImportRow, destination: boolean): string | null {
  if (destination) return row.account?.id ?? null
  return row.transaction_type === 'transfer' ? (row.counter_account?.id ?? null) : null
}

function QueueAccountPicker({
  row,
  field,
  accounts,
  accountsById,
  accountsByName,
  proposedOptions,
  disabled,
  onAssignEntity,
}: {
  row: CsvImportRow
  field: Extract<CsvImportAssignmentField, 'account' | 'counter_account'>
  accounts: CsvImportLedgerAccount[] | null
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
  proposedOptions: CsvImportAssignmentOption[]
  disabled: boolean
  onAssignEntity: (
    rowId: string,
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ) => void
}) {
  const destination = field === 'counter_account'
  const entity = destination ? row.counter_account : row.account
  const accountName = entity?.name?.trim() ?? ''
  const account = assignedLedgerAccount(entity, accountsById, accountsByName)
  return (
    <AccountAssignmentPicker
      label={accountName || 'Add account'}
      filled={Boolean(accountName)}
      account={account ?? null}
      ariaLabel={`Set ${destination ? 'destination ' : ''}account for row ${row.row_number}`}
      disabled={disabled}
      accounts={accounts}
      proposedOptions={proposedOptions}
      disabledAccountId={counterpartAccountId(row, destination)}
      onSelect={(option) => onAssignEntity(row.id, field, option)}
    />
  )
}

const QueueAccountCell = memo(function QueueAccountCell({
  row,
  accounts,
  accountsById,
  accountsByName,
  proposedOptions,
  disabled,
  suggestionActionsDisabled,
  onAssignEntity,
  onAcceptSuggestion,
  onRejectSuggestion,
}: {
  row: CsvImportRow
  accounts: CsvImportLedgerAccount[] | null
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
  proposedOptions: CsvImportAssignmentOption[]
  disabled: boolean
  suggestionActionsDisabled: boolean
  onAssignEntity: (
    rowId: string,
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ) => void
  onAcceptSuggestion: (item: CsvReviewResolutionItem) => void
  onRejectSuggestion: (itemId: string) => void
}) {
  const picker = (field: Extract<CsvImportAssignmentField, 'account' | 'counter_account'>) => {
    const target = field === 'account' ? 'source_account' : 'destination_account'
    const suggestion = resolvedRowSuggestion(row, target)
    const account = suggestedAccount(
      suggestion,
      field === 'account' ? 'source' : 'destination',
      row.id
    )
    if (suggestion && account) {
      return (
        <MetaSuggestionPill
          confirmLabel={`Accept AI ${field === 'account' ? 'source' : 'destination'} account ${account.name}`}
          dismissLabel={`Reject AI ${field === 'account' ? 'source' : 'destination'} account ${account.name}`}
          disabled={disabled || suggestionActionsDisabled}
          onConfirm={() => onAcceptSuggestion(suggestion)}
          onDismiss={() => onRejectSuggestion(suggestion.id)}
          className="max-w-full"
        >
          <span className="truncate">{account.name}</span>
        </MetaSuggestionPill>
      )
    }
    return (
      <QueueAccountPicker
        row={row}
        field={field}
        accounts={accounts}
        accountsById={accountsById}
        accountsByName={accountsByName}
        proposedOptions={proposedOptions}
        disabled={disabled}
        onAssignEntity={onAssignEntity}
      />
    )
  }

  const typeSuggestion = resolvedRowSuggestion(row, 'transaction_type')
  const isTransfer =
    row.transaction_type === 'transfer' || suggestedTransactionType(typeSuggestion) === 'transfer'
  if (isTransfer) {
    return (
      <span className="inline-flex min-w-0 max-w-full items-center gap-1">
        {picker('account')}
        <HugeiconsIcon
          icon={ArrowLeftRightIcon}
          size={10}
          strokeWidth={1.8}
          className="shrink-0 text-zinc-400"
          aria-hidden
        />
        {picker('counter_account')}
      </span>
    )
  }
  return picker('account')
})

const QueueTypeCell = memo(function QueueTypeCell({
  row,
  disabled,
  suggestionActionsDisabled,
  onUpdateTransactionType,
  onAcceptSuggestion,
  onRejectSuggestion,
}: {
  row: CsvImportRow
  disabled: boolean
  suggestionActionsDisabled: boolean
  onUpdateTransactionType: (rowId: string, value: CsvImportRowTransactionType) => void
  onAcceptSuggestion: (item: CsvReviewResolutionItem) => void
  onRejectSuggestion: (itemId: string) => void
}) {
  const suggestion = resolvedRowSuggestion(row, 'transaction_type')
  const suggestedType = suggestedTransactionType(suggestion)
  const suggestedLabel = CSV_IMPORT_TRANSACTION_TYPE_OPTIONS.find(
    (option) => option.value === suggestedType
  )?.label
  return (
    <div role="cell" className="relative z-[1] min-w-0">
      {suggestion && suggestedLabel ? (
        <MetaSuggestionPill
          confirmLabel={`Accept AI transaction type ${suggestedLabel}`}
          dismissLabel={`Reject AI transaction type ${suggestedLabel}`}
          disabled={disabled || suggestionActionsDisabled}
          onConfirm={() => onAcceptSuggestion(suggestion)}
          onDismiss={() => onRejectSuggestion(suggestion.id)}
          className="max-w-full"
        >
          <span className="truncate">{suggestedLabel}</span>
        </MetaSuggestionPill>
      ) : (
        <CsvImportTransactionTypeSelect
          row={row}
          pending={disabled}
          onUpdateTransactionType={(value) => onUpdateTransactionType(row.id, value)}
        />
      )}
    </div>
  )
})

const QueueCategoryCell = memo(function QueueCategoryCell({
  row,
  categories,
  disabled,
  suggestionActionsDisabled,
  onAssignEntity,
  onAcceptSuggestion,
  onRejectSuggestion,
}: {
  row: CsvImportRow
  categories: CategoryRecord[]
  disabled: boolean
  suggestionActionsDisabled: boolean
  onAssignEntity: (
    rowId: string,
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ) => void
  onAcceptSuggestion: (item: CsvReviewResolutionItem) => void
  onRejectSuggestion: (itemId: string) => void
}) {
  const category = row.category
  const suggestion = resolvedRowSuggestion(row, 'category')
  const proposedCategory = suggestedCategory(suggestion, row.id)
  const commit = (categoryId: string) => {
    const next = categories.find((item) => item.id === categoryId)
    if (!next) return
    onAssignEntity(row.id, 'category', {
      id: next.id,
      name: next.name,
      path: next.full_path || next.name,
      type: String(next.type),
    })
  }
  return (
    <div role="cell" className="relative z-[1] min-w-0">
      {suggestion && proposedCategory ? (
        <MetaSuggestionPill
          confirmLabel={`Accept AI category ${proposedCategory.name}`}
          dismissLabel={`Reject AI category ${proposedCategory.name}`}
          disabled={disabled || suggestionActionsDisabled}
          onConfirm={() => onAcceptSuggestion(suggestion)}
          onDismiss={() => onRejectSuggestion(suggestion.id)}
          className="max-w-full"
        >
          <CategoryTreeMarker color={defaultColorForName(proposedCategory.name)} />
          <span className="truncate">{proposedCategory.path.at(-1) || proposedCategory.name}</span>
        </MetaSuggestionPill>
      ) : (
        <CategoryPicker
          value={category?.id ?? ''}
          categories={categories}
          allowClear={false}
          disabled={disabled}
          onValueChange={commit}
          trigger={
            category?.name ? (
              <MetaFilledPill
                label={category.path?.at(-1) || category.name}
                leading={<CategoryTreeMarker color={defaultColorForName(category.name)} />}
                aria-label={`Change category for row ${row.row_number}`}
                disabled={disabled}
              />
            ) : (
              <DashedAddPill
                label="Add category"
                aria-label={`Set category for row ${row.row_number}`}
                disabled={disabled}
              />
            )
          }
        />
      )}
    </div>
  )
})

function QueueAiStatusTooltip({
  label,
  tooltip,
  className,
  children,
}: {
  label: string
  tooltip: string
  className?: string
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          className={cn('inline-flex items-center justify-center outline-none', className)}
          aria-label={label}
        >
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent side="right" className="w-max max-w-none px-2 py-1 text-[11px] leading-4">
        {tooltip}
      </TooltipContent>
    </Tooltip>
  )
}

const QUEUE_AI_STATUS_COPY: Record<
  NonNullable<CsvImportRow['ai_resolution_status']>,
  { label: string; tooltip: string }
> = {
  unprocessed: {
    label: 'AI unprocessed',
    tooltip: 'Ready for Intelligence Resolve.',
  },
  queued: {
    label: 'AI resolution queued',
    tooltip: 'Resolve queued for this row.',
  },
  working: {
    label: 'AI resolution in progress',
    tooltip: 'Resolve is working on this row.',
  },
  ready: {
    label: 'AI resolution ready',
    tooltip: 'AI fixes ready to review or accept.',
  },
  needs_user: {
    label: 'AI needs your input',
    tooltip: 'AI could not resolve this. Needs your input.',
  },
  accepted: {
    label: 'AI fixes applied',
    tooltip: 'AI fixes applied to this row.',
  },
  stale: {
    label: 'AI resolution outdated',
    tooltip: 'Row changed after resolve. Run again if needed.',
  },
  failed: {
    label: 'AI failed',
    tooltip: 'Resolve failed. Retry or fix manually.',
  },
}

const QueueAiStatus = memo(function QueueAiStatus({ row }: { row: CsvImportRow }) {
  const status = row.ai_resolution_status
  if (!status || status === 'unprocessed') {
    const copy = status ? QUEUE_AI_STATUS_COPY[status] : null
    return (
      <QueueAiStatusTooltip
        label={copy?.label ?? 'AI unprocessed'}
        tooltip={copy?.tooltip ?? 'Ready for Intelligence Resolve.'}
        className="text-zinc-400"
      >
        <HugeiconsIcon icon={CircleIcon} size={12} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  const copy = QUEUE_AI_STATUS_COPY[status] ?? {
    label: status,
    tooltip: status,
  }
  if (status === 'failed') {
    return (
      <QueueAiStatusTooltip label={copy.label} tooltip={copy.tooltip} className="text-red-500">
        <HugeiconsIcon icon={Alert02Icon} size={13} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'queued' || status === 'working') {
    return (
      <QueueAiStatusTooltip label={copy.label} tooltip={copy.tooltip} className="text-zinc-500">
        <LoaderCircle className="size-3 animate-spin" aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'ready') {
    return (
      <QueueAiStatusTooltip label={copy.label} tooltip={copy.tooltip} className="text-emerald-500">
        <HugeiconsIcon icon={GitPullRequestCreateArrow} size={15} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'needs_user') {
    return (
      <QueueAiStatusTooltip label={copy.label} tooltip={copy.tooltip} className="text-amber-500">
        <HugeiconsIcon icon={GitPullRequestClosedIcon} size={14} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'accepted') {
    return (
      <QueueAiStatusTooltip label={copy.label} tooltip={copy.tooltip} className="text-violet-500">
        <HugeiconsIcon icon={GitMergeIcon} size={15} strokeWidth={1.8} aria-hidden />
      </QueueAiStatusTooltip>
    )
  }
  if (status === 'stale') {
    return (
      <QueueAiStatusTooltip
        label={copy.label}
        tooltip={copy.tooltip}
        className="text-[11px] text-zinc-500"
      >
        Changed
      </QueueAiStatusTooltip>
    )
  }
  return (
    <QueueAiStatusTooltip
      label={copy.label}
      tooltip={copy.tooltip}
      className="text-[11px] text-zinc-500"
    >
      {status}
    </QueueAiStatusTooltip>
  )
})

const QueueDescriptionCell = memo(function QueueDescriptionCell({
  row,
  active,
  disabled,
  onActivate,
  onUpdateDescription,
  buttonRefs,
}: {
  row: CsvImportRow
  active: boolean
  disabled: boolean
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const title = rowTitle(row)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(row.description ?? '')
  const saveInFlightRef = useRef(false)

  const saveDescription = async () => {
    if (saveInFlightRef.current) return
    const description = draft.trim()
    if (!description || description === row.description?.trim()) {
      setDraft(row.description ?? '')
      setEditing(false)
      return
    }
    saveInFlightRef.current = true
    try {
      if (await onUpdateDescription(row.id, description)) {
        setEditing(false)
      }
    } finally {
      saveInFlightRef.current = false
    }
  }

  return (
    <div role="cell" className="relative z-[1] min-w-0">
      {editing ? (
        <input
          autoFocus
          aria-label={`Edit description for row ${row.row_number}`}
          value={draft}
          maxLength={500}
          disabled={disabled}
          onClick={(event) => event.stopPropagation()}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => void saveDescription()}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void saveDescription()
            } else if (event.key === 'Escape') {
              event.preventDefault()
              setDraft(row.description ?? '')
              setEditing(false)
            }
          }}
          className="relative z-[2] -ml-1.5 block h-6 w-full max-w-full rounded-md border-0 bg-white px-1.5 text-[13px] font-medium leading-5 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)] outline-none"
        />
      ) : (
        <button
          ref={(node) => {
            if (node) buttonRefs.current.set(row.id, node)
            else buttonRefs.current.delete(row.id)
          }}
          type="button"
          disabled={disabled}
          aria-current={active ? 'true' : undefined}
          aria-label={`Review row ${row.row_number}: ${title}`}
          onClick={() => {
            onActivate(row.id)
            setDraft(row.description ?? '')
            setEditing(true)
          }}
          className="relative z-[2] -ml-1.5 box-border block h-6 max-w-full rounded-md bg-transparent px-1.5 text-left text-[13px] font-medium leading-5 text-zinc-900 outline-none transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]"
        >
          <span className="block truncate">{title}</span>
        </button>
      )}
    </div>
  )
})

const ReviewQueueRow = memo(function ReviewQueueRow({
  row,
  active,
  selected,
  selectedAbove,
  selectedBelow,
  dimmed,
  showRecurringRuns,
  disabled,
  suggestionActionsDisabled,
  accounts,
  accountsById,
  accountsByName,
  proposedAccountOptions,
  categoryOptions,
  onActivate,
  onUpdateDescription,
  onAssignEntity,
  onUpdateTransactionType,
  onAcceptSuggestion,
  onRejectSuggestion,
  onToggleSelect,
  onPaintStart,
  onPaintEnter,
  painting,
  buttonRefs,
}: {
  row: CsvImportRow
  active: boolean
  selected: boolean
  selectedAbove: boolean
  selectedBelow: boolean
  /** Selected but no longer in the active server filter — keep visible, mute copy. */
  dimmed: boolean
  /** The server compacted a recurring series to this representative row. */
  showRecurringRuns: boolean
  disabled: boolean
  suggestionActionsDisabled: boolean
  accountsById: Map<string, CsvImportLedgerAccount>
  accountsByName: Map<string, CsvImportLedgerAccount>
  accounts: CsvImportLedgerAccount[] | null
  proposedAccountOptions: CsvImportAssignmentOption[]
  categoryOptions: CategoryRecord[]
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  onAssignEntity: (
    rowId: string,
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ) => void
  onUpdateTransactionType: (rowId: string, value: CsvImportRowTransactionType) => void
  onAcceptSuggestion: (item: CsvReviewResolutionItem) => void
  onRejectSuggestion: (itemId: string) => void
  onToggleSelect: (rowId: string) => void
  onPaintStart: (rowId: string) => void
  onPaintEnter: (rowId: string) => void
  painting: boolean
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const title = rowTitle(row)

  return (
    <div
      role="row"
      data-csv-review-row
      data-csv-review-row-dimmed={dimmed ? 'true' : undefined}
      onPointerDown={(event) => {
        if (
          disabled ||
          event.button !== 0 ||
          (event.target as HTMLElement).closest(
            'button, input, textarea, select, a, [role="checkbox"], [contenteditable="true"]'
          )
        ) {
          return
        }
        event.preventDefault()
        onPaintStart(row.id)
      }}
      onPointerEnter={() => {
        if (!disabled) onPaintEnter(row.id)
      }}
      onClick={(event) => {
        if (disabled) return
        const target = event.target as HTMLElement
        if (target.closest('button, input, [role="checkbox"]')) return
        onActivate(row.id)
      }}
      className={cn(
        'group relative isolate grid h-11 cursor-pointer items-center gap-2 rounded-[10px] py-2 text-[13px]',
        painting && '[&>*]:pointer-events-none',
        dimmed &&
          'text-zinc-400 [&_[role=cell]]:text-zinc-400 [&_button]:!text-zinc-400 [&_.text-zinc-900]:!text-zinc-400 [&_.text-zinc-700]:!text-zinc-400 [&_.text-zinc-600]:!text-zinc-400 [&_span]:!text-zinc-400'
      )}
      style={CSV_IMPORT_REVIEW_QUEUE_GRID_STYLE}
    >
      <span
        aria-hidden
        data-csv-review-row-background
        className={cn(
          'pointer-events-auto absolute inset-y-0 -left-11 -right-4 z-0 transition-colors',
          selected
            ? [
                'bg-zinc-100 group-hover:bg-zinc-100',
                selectedAbove ? 'rounded-t-none' : 'rounded-t-[10px]',
                selectedBelow ? 'rounded-b-none' : 'rounded-b-[10px]',
              ]
            : 'rounded-[10px] group-hover:bg-zinc-100/80'
        )}
      />

      <div role="cell" className="relative z-[1] tabular-nums text-zinc-600">
        <CategorySelectionCheckbox
          checked={selected}
          onCheckedChange={() => onToggleSelect(row.id)}
          label={`Select row ${row.row_number}: ${title}`}
          className={cn(
            'absolute -left-8 top-1/2 z-[3] -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100',
            selected && 'opacity-100'
          )}
        />
        {showRecurringRuns && row.recurring ? (
          <span
            aria-label={`${row.recurring.occurrences} recurring occurrences`}
            className="inline-flex items-center gap-1"
          >
            <span>{row.recurring.occurrences}</span>
            <HugeiconsIcon
              icon={RepeatIcon}
              size={12}
              strokeWidth={1.6}
              className="text-zinc-400"
              aria-hidden
            />
          </span>
        ) : (
          row.row_number
        )}
      </div>

      <div role="cell" className="relative z-[1] flex items-center justify-center">
        <QueueAiStatus row={row} />
      </div>

      <QueueDescriptionCell
        row={row}
        active={active}
        disabled={disabled}
        onActivate={onActivate}
        onUpdateDescription={onUpdateDescription}
        buttonRefs={buttonRefs}
      />

      <div role="cell" className="relative z-[1] min-w-0">
        <QueueAccountCell
          row={row}
          accounts={accounts}
          accountsById={accountsById}
          accountsByName={accountsByName}
          proposedOptions={proposedAccountOptions}
          disabled={disabled}
          suggestionActionsDisabled={suggestionActionsDisabled}
          onAssignEntity={onAssignEntity}
          onAcceptSuggestion={onAcceptSuggestion}
          onRejectSuggestion={onRejectSuggestion}
        />
      </div>

      <QueueAmountCell amount={row.amount} currency={row.currency} />
      <QueueTypeCell
        row={row}
        disabled={disabled}
        suggestionActionsDisabled={suggestionActionsDisabled}
        onUpdateTransactionType={onUpdateTransactionType}
        onAcceptSuggestion={onAcceptSuggestion}
        onRejectSuggestion={onRejectSuggestion}
      />
      <QueueCategoryCell
        row={row}
        categories={categoryOptions}
        disabled={disabled}
        suggestionActionsDisabled={suggestionActionsDisabled}
        onAssignEntity={onAssignEntity}
        onAcceptSuggestion={onAcceptSuggestion}
        onRejectSuggestion={onRejectSuggestion}
      />
    </div>
  )
})

export function CsvImportReviewQueue({
  data,
  accounts = null,
  proposedAccountOptions = [],
  categoryOptions,
  showRecurringRuns = false,
  activeRowId,
  selectedIds,
  dimmedRowIds,
  refreshing,
  suggestionActionsDisabled,
  onActivate,
  onUpdateDescription,
  onAssignEntity,
  onUpdateTransactionType,
  onAcceptSuggestion,
  onRejectSuggestion,
  onToggleSelect,
  onToggleSelectAll,
  buttonRefs,
}: {
  data: CsvImportRowsResponse
  /** Ledger metadata for Account Detail-style identity pills. */
  accounts?: CsvImportLedgerAccount[] | null
  proposedAccountOptions?: CsvImportAssignmentOption[]
  categoryOptions: CategoryRecord[]
  showRecurringRuns?: boolean
  activeRowId: string | null
  selectedIds: Set<string>
  /** Rows pinned in the queue after leaving the active filter (still selected). */
  dimmedRowIds?: Set<string>
  refreshing: boolean
  suggestionActionsDisabled: boolean
  onActivate: (rowId: string) => void
  onUpdateDescription: (rowId: string, description: string) => Promise<boolean>
  onAssignEntity: (
    rowId: string,
    field: CsvImportAssignmentField,
    option: CsvImportAssignmentOption
  ) => void
  onUpdateTransactionType: (rowId: string, value: CsvImportRowTransactionType) => void
  onAcceptSuggestion: (item: CsvReviewResolutionItem) => void
  onRejectSuggestion: (itemId: string) => void
  onToggleSelect: (rowId: string) => void
  onToggleSelectAll: (ids: string[]) => void
  buttonRefs: MutableRefObject<Map<string, HTMLButtonElement>>
}) {
  const accountsById = useMemo(() => {
    const map = new Map<string, CsvImportLedgerAccount>()
    for (const account of accounts ?? []) map.set(account.id, account)
    return map
  }, [accounts])
  const accountsByName = useMemo(() => {
    const map = new Map<string, CsvImportLedgerAccount>()
    for (const account of accounts ?? []) map.set(account.name.toLocaleLowerCase(), account)
    return map
  }, [accounts])
  const onActivateRef = useRef(onActivate)
  const onUpdateDescriptionRef = useRef(onUpdateDescription)
  onActivateRef.current = onActivate
  onUpdateDescriptionRef.current = onUpdateDescription
  const activateRow = useCallback((rowId: string) => onActivateRef.current(rowId), [])
  const updateDescription = useCallback(
    (rowId: string, description: string) => onUpdateDescriptionRef.current(rowId, description),
    []
  )
  const rowCacheRef = useRef(new Map<string, { signature: string; row: CsvImportRow }>())
  const stableItems = useMemo(() => {
    const cache = rowCacheRef.current
    const visible = new Set<string>()
    const items = data.items.map((row) => {
      visible.add(row.id)
      const signature = JSON.stringify(row)
      const cached = cache.get(row.id)
      if (cached?.signature === signature) return cached.row
      cache.set(row.id, { signature, row })
      return row
    })
    if (cache.size > 1_000) {
      for (const rowId of cache.keys()) {
        if (cache.size <= 1_000) break
        if (!visible.has(rowId)) cache.delete(rowId)
      }
    }
    return items
  }, [data.items])
  const visibleIds = useMemo(() => stableItems.map((row) => row.id), [stableItems])
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id))
  const someSelected = visibleIds.some((id) => selectedIds.has(id))
  const selectedAdjacency = useMemo(() => {
    const adjacency = new Map<string, { above: boolean; below: boolean }>()
    visibleIds.forEach((id, index) => {
      if (!selectedIds.has(id)) return
      adjacency.set(id, {
        above: index > 0 && selectedIds.has(visibleIds[index - 1]),
        below: index < visibleIds.length - 1 && selectedIds.has(visibleIds[index + 1]),
      })
    })
    return adjacency
  }, [selectedIds, visibleIds])
  const [painting, setPainting] = useState(false)
  const paintSelectRef = useRef<{
    active: boolean
    mode: 'add' | 'remove'
    visited: Set<string>
  } | null>(null)
  const selectedIdsRef = useRef(selectedIds)
  selectedIdsRef.current = selectedIds

  useEffect(() => {
    const endPaint = () => {
      if (!paintSelectRef.current?.active) return
      paintSelectRef.current = null
      setPainting(false)
    }
    window.addEventListener('pointerup', endPaint)
    window.addEventListener('pointercancel', endPaint)
    return () => {
      window.removeEventListener('pointerup', endPaint)
      window.removeEventListener('pointercancel', endPaint)
    }
  }, [])

  const startPaint = useCallback(
    (rowId: string) => {
      const mode = selectedIdsRef.current.has(rowId) ? 'remove' : 'add'
      paintSelectRef.current = { active: true, mode, visited: new Set([rowId]) }
      setPainting(true)
      onToggleSelect(rowId)
    },
    [onToggleSelect]
  )

  const enterPaint = useCallback(
    (rowId: string) => {
      const session = paintSelectRef.current
      if (!session?.active || session.visited.has(rowId)) return
      session.visited.add(rowId)
      const selected = selectedIdsRef.current.has(rowId)
      if ((session.mode === 'add' && !selected) || (session.mode === 'remove' && selected)) {
        onToggleSelect(rowId)
      }
    },
    [onToggleSelect]
  )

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
        <p className="mt-3 text-sm font-medium text-zinc-800">No rows match this filter</p>
      </div>
    )
  }

  return (
    <div
      className="scrollbar-hide h-full w-full min-w-0 overflow-auto pb-28 pl-6 pr-6 pt-1 lg:pr-8"
      aria-busy={refreshing}
    >
      <div
        role="table"
        aria-label="CSV rows awaiting review"
        className="w-full overflow-visible bg-white pl-10"
        style={{ minWidth: `${CSV_IMPORT_REVIEW_QUEUE_MIN_WIDTH_REM}rem` }}
        data-csv-review-queue
      >
        <div
          role="row"
          className="grid items-center gap-2 py-3 text-[11px] font-medium text-zinc-500"
          style={CSV_IMPORT_REVIEW_QUEUE_GRID_STYLE}
        >
          <div role="columnheader" className="group/header relative">
            <CategorySelectionCheckbox
              checked={allSelected ? true : someSelected ? 'indeterminate' : false}
              onCheckedChange={() => onToggleSelectAll(visibleIds)}
              label="Select all visible rows"
              className={cn(
                'absolute -left-8 top-1/2 -translate-y-1/2 focus-visible:opacity-100',
                someSelected ? 'opacity-100' : 'opacity-0 group-hover/header:opacity-100'
              )}
            />
            Row
          </div>
          <div role="columnheader" aria-label="AI" />
          <div role="columnheader">Transaction</div>
          <div role="columnheader">Account</div>
          <div role="columnheader">Amount</div>
          <div role="columnheader">Type</div>
          <div role="columnheader">Category</div>
        </div>

        <div role="rowgroup">
          {stableItems.map((row) => (
            <ReviewQueueRow
              key={row.id}
              row={row}
              active={row.id === activeRowId}
              selected={selectedIds.has(row.id)}
              selectedAbove={selectedAdjacency.get(row.id)?.above ?? false}
              selectedBelow={selectedAdjacency.get(row.id)?.below ?? false}
              dimmed={dimmedRowIds?.has(row.id) ?? false}
              showRecurringRuns={showRecurringRuns}
              disabled={refreshing}
              suggestionActionsDisabled={suggestionActionsDisabled}
              accounts={accounts}
              accountsById={accountsById}
              accountsByName={accountsByName}
              proposedAccountOptions={proposedAccountOptions}
              categoryOptions={categoryOptions}
              onActivate={activateRow}
              onUpdateDescription={updateDescription}
              onAssignEntity={onAssignEntity}
              onUpdateTransactionType={onUpdateTransactionType}
              onAcceptSuggestion={onAcceptSuggestion}
              onRejectSuggestion={onRejectSuggestion}
              onToggleSelect={onToggleSelect}
              onPaintStart={startPaint}
              onPaintEnter={enterPaint}
              painting={painting}
              buttonRefs={buttonRefs}
            />
          ))}
        </div>
      </div>
    </div>
  )
}
