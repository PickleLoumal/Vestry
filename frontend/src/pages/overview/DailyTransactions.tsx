// @refresh reset
import {
  lazy,
  memo,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  TransactionCard,
  type TransactionMetaField,
} from '@/components/transactions/TransactionCard'
import {
  isBalanceReconciliationTransaction,
  type TransactionResponse,
} from '@/components/transactions/types'
import type { TransactionCategoryRecord } from '@/components/transactions/categoryResolve'
import { Skeleton } from '@/components/ui/skeleton'
import { useCategories } from '@/features/categories/hooks'
import { useNavigationState } from '@/components/layout/NavigationState'
import './weekly-transactions.css'
import { useTransactionWindow } from './useTransactionWindow'
import { TransactionArrivalMotion } from './TransactionArrivalMotion'
import { HeightReveal } from '@/components/ui/HeightReveal'
import {
  forwardTransactionPillClick,
  transactionPillKey,
  useTransactionPillMenu,
} from '@/components/transactions/TransactionPillMenu'

const MetaEditor = lazy(() => import('@/components/transactions/TransactionMetaEditor'))
const TransactionEditor = lazy(() =>
  import('@/components/transactions/TransactionEditorDialog').then((module) => ({
    default: module.TransactionEditorDialog,
  }))
)
const ROW_HEIGHT = 44

function FullEditor({
  transaction,
  onClose,
}: { transaction: TransactionResponse; onClose: () => void }) {
  const categories = useCategories()
  return (
    <TransactionEditor
      open
      transaction={transaction}
      categories={categories.data?.items ?? []}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    />
  )
}

export const DailyTransactions = memo(function DailyTransactions({
  date,
  rows,
  categoriesById,
  chargeCounts,
  pending,
  failed,
  onRetry,
}: {
  date: string
  rows: TransactionResponse[]
  categoriesById: ReadonlyMap<string, TransactionCategoryRecord>
  chargeCounts: Readonly<Record<string, number>> | null
  pending: boolean
  failed: boolean
  onRetry: () => void
}) {
  const [active, setActive] = useNavigationState<string | null>(`overview:daily:${date}:active`, null)
  const { current, closing, request, close, exited, dismissDate } = useTransactionPillMenu()
  const editing = current?.date === date ? current : null
  const [fullEdit, setFullEdit] = useState<string | null>(null)
  const [showAll, setShowAll] = useNavigationState(`overview:daily:${date}:show-all`, false)
  const preview = !showAll && rows.length > 3
  const listRef = useRef<HTMLUListElement>(null)
  const indexById = useMemo(() => new Map(rows.map((row, index) => [row.id, index])), [rows])
  const activeIndex = active ? indexById.get(active) : undefined
  const { virtual, start, end, activeOutsideViewport, scrollToActive } = useTransactionWindow(
    listRef,
    rows.length,
    activeIndex,
    preview
  )
  const visible = rows
    .slice(start, end)
    .map((row, offset) => ({ row, index: start + offset, pinned: false }))
  const editingIndex = editing ? indexById.get(editing.id) : undefined
  // Preserve an open picker and its draft while the user scrolls its row out of view.
  if (editingIndex !== undefined && (editingIndex < start || editingIndex >= end)) {
    visible.push({ row: rows[editingIndex], index: editingIndex, pinned: true })
  }
  const editMetadata = useCallback(
    (id: string, field: TransactionMetaField) => request(date, id, field),
    [date, request]
  )
  const editFull = useCallback(
    (id: string) => {
      setActive(id)
      setFullEdit(id)
    },
    [setActive]
  )
  const closeMeta = useCallback(() => {
    if (editing) close(editing.generation)
  }, [editing, close])
  const exitMeta = useCallback(() => {
    if (editing) exited(editing.generation)
  }, [editing, exited])
  useEffect(() => {
    if (editing && !indexById.has(editing.id)) {
      if (closing) exitMeta()
      else closeMeta()
    }
  }, [editing, indexById, closing, closeMeta, exitMeta])
  const closeFull = useCallback(() => setFullEdit(null), [])
  const editedTransaction = fullEdit ? rows.find((row) => row.id === fullEdit) : null
  if (pending) return <Skeleton variant="shimmer" className="mt-3 h-9 w-full" />
  if (failed && !rows.length)
    return (
      <div className="mt-3 flex items-baseline gap-2 text-sm vestry-text-muted">
        <p>Couldn’t load this day’s transactions.</p>
        <button
          type="button"
          className="text-foreground underline underline-offset-4"
          onClick={onRetry}
        >
          Retry
        </button>
      </div>
    )
  if (!rows.length)
    return <p className="mt-3 text-sm vestry-text-muted">No transactions for this day.</p>
  return (
    <div className={`weekly-transactions relative mt-3${rows.length > 3 ? ' pb-4' : ''}`}>
      <TransactionArrivalMotion rows={rows} listRef={listRef} />
      <HeightReveal
        open={!preview}
        keepMounted
        collapsedHeight={3 * ROW_HEIGHT}
        collapsedOpacity={1}
        className={`-mx-2 px-2${preview ? ' daily-transactions-preview' : ''}`}
      >
        <ul
          ref={listRef}
          id={`transactions-${date}`}
          aria-label={`Transactions for ${date}`}
          style={
            virtual
              ? {
                  position: 'relative',
                  paddingTop: start * ROW_HEIGHT,
                  paddingBottom: (rows.length - end) * ROW_HEIGHT,
                }
              : undefined
          }
        >
          {visible.map(({ row, index, pinned }) => (
            <DailyTransactionRow
              key={row.id}
              row={row}
              category={row.category_id ? categoriesById.get(row.category_id) : undefined}
              date={date}
              index={index}
              pinned={pinned}
              previewClipped={preview && index >= 3}
              rowCount={rows.length}
              active={active === row.id}
              chargeCount={
                row.subscription_id && chargeCounts
                  ? (chargeCounts[row.subscription_id] ?? 0)
                  : null
              }
              editingField={editing && editing.id === row.id ? editing.field : null}
              menuOpen={!closing}
              onEditMetadata={editMetadata}
              onCloseMeta={closeMeta}
              onExitMeta={exitMeta}
              onEditFull={editFull}
            />
          ))}
        </ul>
      </HeightReveal>
      {rows.length > 3 ? (
        <button
          type="button"
          aria-expanded={showAll}
          aria-controls={`transactions-${date}`}
          className="absolute bottom-0 left-1/2 -translate-x-1/2 rounded-sm text-[12px] leading-4 text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-border-strong"
          onClick={() => {
            setShowAll((value) => !value)
            if (showAll) dismissDate(date)
          }}
        >
          {showAll ? 'See less' : `Show ${rows.length - 3} more`}
        </button>
      ) : null}
      {activeOutsideViewport ? (
        <button
          type="button"
          className="mx-4 mt-1 text-xs text-subtle hover:text-foreground"
          onClick={scrollToActive}
        >
          Back to active transaction
        </button>
      ) : null}
      {editedTransaction ? (
        <Suspense fallback={<Skeleton className="h-4 w-20" />}>
          <FullEditor transaction={editedTransaction} onClose={closeFull} />
        </Suspense>
      ) : null}
    </div>
  )
})

interface DailyTransactionRowProps {
  category?: TransactionCategoryRecord
  row: TransactionResponse
  date: string
  index: number
  rowCount: number
  pinned: boolean
  previewClipped: boolean
  active: boolean
  chargeCount: number | null
  editingField: TransactionMetaField | null
  menuOpen: boolean
  onEditMetadata: (id: string, field: TransactionMetaField) => void
  onEditFull: (id: string) => void
  onCloseMeta: () => void
  onExitMeta: () => void
}
const DailyTransactionRow = memo(function DailyTransactionRow({
  row,
  category,
  date,
  index,
  rowCount,
  pinned,
  previewClipped,
  active,
  chargeCount,
  editingField,
  menuOpen,
  onEditMetadata,
  onEditFull,
  onCloseMeta,
  onExitMeta,
}: DailyTransactionRowProps) {
  const readOnly = isBalanceReconciliationTransaction(row)
  const accountingLocked = readOnly || Boolean(row.subscription_id)
  const renderMetadata = (field: TransactionMetaField, content: ReactNode) => {
    if (
      readOnly ||
      (accountingLocked && (field === 'source' || field === 'destination' || field === 'money'))
    )
      return content
    const label = metadataLabel(field)
    const trigger = (
      <button
        type="button"
        aria-label={`Edit ${label} for ${row.description}`}
        data-transaction-pill={transactionPillKey(date, row.id, field)}
        data-menu-open={editingField === field && menuOpen}
        aria-haspopup="dialog"
        aria-expanded={editingField === field && menuOpen}
        className="weekly-meta-trigger"
        onDoubleClick={(event) => event.stopPropagation()}
        onPointerDown={(event) => event.stopPropagation()}
        onMouseDown={(event) => {
          event.preventDefault()
          event.stopPropagation()
          if (document.activeElement === event.currentTarget) event.currentTarget.blur()
          event.currentTarget.focus({ preventScroll: true })
        }}
        onKeyDown={(event) => {
          event.stopPropagation()
          if (
            (event.key === 'Enter' || event.key === ' ') &&
            !event.metaKey &&
            !event.ctrlKey &&
            !event.altKey &&
            !event.shiftKey
          ) {
            event.preventDefault()
            onEditMetadata(row.id, field)
          }
        }}
        onClick={(event) => {
          // The coordinator owns toggling; do not also run Radix's trigger toggle.
          event.preventDefault()
          event.stopPropagation()
          onEditMetadata(row.id, field)
        }}
      >
        {content}
      </button>
    )
    return editingField === field ? (
      <Suspense fallback={<PendingPill trigger={trigger} open={menuOpen} onExit={onExitMeta} />}>
        <MetaEditor
          transaction={row}
          field={field}
          trigger={trigger}
          open={menuOpen}
          motion={{ onExitComplete: onExitMeta, onClickThrough: forwardTransactionPillClick }}
          onClose={onCloseMeta}
        />
      </Suspense>
    ) : (
      trigger
    )
  }
  return (
    <li
      key={row.id}
      data-transaction-id={row.id}
      style={
        pinned ? { position: 'absolute', top: index * ROW_HEIGHT, left: 0, right: 0 } : undefined
      }
      data-active={active || undefined}
      inert={previewClipped}
      aria-hidden={previewClipped || undefined}
      aria-posinset={index + 1}
      aria-setsize={rowCount}
      className="weekly-transaction-row group/weekly"
      onDoubleClick={() => {
        if (!readOnly) {
          onEditFull(row.id)
        }
      }}
    >
      <TransactionCard
        transaction={row}
        category={category}
        layout="compact"
        subscriptionChargeCount={chargeCount}
        renderMetadata={renderMetadata}
        className="min-w-0 flex-1"
      />
    </li>
  )
})

function PendingPill({
  trigger,
  open,
  onExit,
}: { trigger: ReactNode; open: boolean; onExit: () => void }) {
  // A click can be cancelled while the lazy editor is loading; no visible menu needs an exit.
  useEffect(() => {
    if (!open) onExit()
  }, [open, onExit])
  return trigger
}

function metadataLabel(field: TransactionMetaField) {
  if (field.startsWith('tag:')) return `tag ${field.slice(4)}`
  switch (field) {
    case 'money':
      return 'original amount'
    case 'source':
      return 'account'
    case 'destination':
      return 'destination account'
    default:
      return 'category'
  }
}
