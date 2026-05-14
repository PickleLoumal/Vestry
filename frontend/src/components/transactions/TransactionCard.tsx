import { ArrowLeftRight, Pencil, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { cn, formatCurrency } from '../../lib/utils'
import { useDeleteTransaction } from './api'
import { resolveCategoryIcon } from './categoryResolve'
import { CATEGORY_ICON_DISPLAY, splitCategoryPath } from './categoryUi'
import { type TransactionResponse, isBalanceReconciliationTransaction } from './types'

const TX_LIST_DECIMALS = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

interface TransactionCardProps {
  transaction: TransactionResponse
  onEdit?: (transaction: TransactionResponse) => void
  className?: string
}

export function TransactionCard({ transaction, onEdit, className }: TransactionCardProps) {
  const [isHovered, setIsHovered] = useState(false)
  const deleteTransaction = useDeleteTransaction()
  const readOnly = isBalanceReconciliationTransaction(transaction)
  const canMutate = !readOnly && Boolean(onEdit)
  const categoryDisplay =
    transaction.category_path ?? transaction.category_name ?? transaction.category
  const categoryMeta = splitCategoryPath(categoryDisplay)
  const CategoryIcon = resolveCategoryIcon({
    iconKey: transaction.category_icon_key,
    label: categoryMeta?.parent,
  })

  const type = transaction.type as 'expense' | 'income' | 'transfer'

  const handleDelete = async () => {
    if (readOnly) return
    if (!confirm('Delete this transaction?')) return

    try {
      await deleteTransaction.mutateAsync(transaction.id)
      toast.success('删除成功', {
        description: transaction.description,
      })
    } catch (error) {
      console.error('Failed to delete transaction:', error)
      toast.error(error instanceof Error ? error.message : '删除失败，请重试。')
    }
  }

  const reportingCurrency = transaction.reporting_currency ?? transaction.currency
  const reportingAmount =
    typeof transaction.amount_base === 'number' && Number.isFinite(transaction.amount_base)
      ? transaction.amount_base
      : transaction.amount
  const originalAmount = transaction.original_amount ?? transaction.amount
  const originalCurrency = transaction.original_currency ?? transaction.currency

  // Format amount with sign (journal list: always 2 decimal places)
  const displayAmount =
    type === 'expense'
      ? `-${formatCurrency(reportingAmount, reportingCurrency, TX_LIST_DECIMALS)}`
      : type === 'income'
        ? `+${formatCurrency(reportingAmount, reportingCurrency, TX_LIST_DECIMALS)}`
        : formatCurrency(reportingAmount, reportingCurrency, TX_LIST_DECIMALS)
  const shouldShowOriginalAmount =
    originalCurrency.toUpperCase() !== reportingCurrency.toUpperCase()
  const originalAmountDisplay = shouldShowOriginalAmount
    ? formatCurrency(originalAmount, originalCurrency, TX_LIST_DECIMALS)
    : null

  const amountColor = readOnly
    ? 'text-zinc-500'
    : type === 'income'
      ? 'text-emerald-600'
      : 'text-zinc-900'

  return (
    <div
      className={cn(
        'group relative py-5 px-4 -mx-4 rounded-xl transition-all duration-300 overflow-hidden font-sans',
        readOnly
          ? 'cursor-default text-zinc-500'
          : cn('cursor-default', 'hover:bg-white hover:shadow-[0_2px_20px_-4px_rgba(0,0,0,0.05)]'),
        className
      )}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      onClick={() => {
        if (canMutate) onEdit?.(transaction)
      }}
    >
      <div className="flex items-baseline justify-between gap-12">
        {/* Left: Description & Meta */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-3">
            <span
              className={cn(
                'text-base font-light truncate tracking-tight transition-colors',
                readOnly ? 'text-zinc-500' : 'text-zinc-900 group-hover:text-black'
              )}
            >
              {transaction.description}
            </span>
            {categoryMeta && (
              <span className="inline-flex min-w-0 items-center gap-2 opacity-60 transition-opacity group-hover:opacity-100">
                <span className="inline-flex max-w-[10rem] items-center gap-1.5 rounded-full border border-zinc-200 px-2.5 py-1 text-[10px] font-medium tracking-tight text-zinc-600">
                  <CategoryIcon
                    {...CATEGORY_ICON_DISPLAY}
                    size={14}
                    className="shrink-0 text-zinc-600"
                    aria-hidden
                  />
                  <span className="truncate">{categoryMeta.parent}</span>
                </span>
                {categoryMeta.child && (
                  <span className="truncate text-[11px] font-medium text-zinc-500">
                    {categoryMeta.child}
                  </span>
                )}
              </span>
            )}
          </div>

          <div className="mt-1.5 flex items-center gap-3 text-[11px] text-zinc-400 font-mono tracking-tight opacity-60 group-hover:opacity-100 transition-opacity min-w-0">
            {type === 'transfer' &&
            (transaction.source_account || transaction.destination_account) ? (
              <span className="flex min-w-0 items-center gap-1.5">
                {transaction.source_account ? (
                  <span className="truncate">{transaction.source_account}</span>
                ) : null}
                <ArrowLeftRight
                  className="size-3 shrink-0 opacity-70"
                  strokeWidth={1.5}
                  aria-hidden
                />
                {transaction.destination_account ? (
                  <span className="truncate">{transaction.destination_account}</span>
                ) : (
                  <span className="truncate text-zinc-500">—</span>
                )}
              </span>
            ) : (
              transaction.source_account && <span>{transaction.source_account}</span>
            )}
          </div>
        </div>

        {/* Right: Amount */}
        <div
          className={cn(
            'flex flex-col items-end whitespace-nowrap tabular-nums transition-transform duration-300',
            canMutate && 'group-hover:-translate-x-2',
            amountColor
          )}
        >
          <div className="text-lg font-light tracking-tight">{displayAmount}</div>
          {originalAmountDisplay && (
            <div className="mt-1 text-[11px] font-mono tracking-tight text-zinc-400">
              Original {originalAmountDisplay}
            </div>
          )}
        </div>
      </div>

      {/* Floating Actions - Gradient fade from right */}
      {canMutate ? (
        <div
          className={cn(
            'absolute right-0 top-0 bottom-0 flex items-center gap-3 pr-6 pl-12 transition-all duration-500 z-10',
            'bg-gradient-to-l from-white via-white/95 to-transparent backdrop-blur-sm',
            isHovered ? 'opacity-100 translate-x-0' : 'opacity-0 translate-x-4 pointer-events-none'
          )}
        >
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              onEdit?.(transaction)
            }}
            className="p-2 text-zinc-400 hover:text-zinc-900 transition-colors rounded-full hover:bg-zinc-100/50"
            title="Edit transaction"
          >
            <Pencil className="size-4" />
          </button>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              void handleDelete()
            }}
            disabled={deleteTransaction.isPending}
            className="p-2 text-zinc-400 hover:text-red-600 transition-colors rounded-full hover:bg-red-50/50"
            title="Delete transaction"
          >
            <Trash2 className="size-4" />
          </button>
        </div>
      ) : null}
    </div>
  )
}
