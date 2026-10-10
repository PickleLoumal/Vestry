import { toastIcons } from '@/components/ui/toast-icons'
import type {
  ProposalGroupView,
  ProposalItemView,
} from '@/components/tool-permission/proposals/types'
import {
  invalidateLedgerDerivedQueries,
  undoCreatedTransaction,
  undoUpdatedTransaction,
} from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { deleteCategory } from '@/features/categories/api'
import type { QueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { toast } from 'sonner'

type Navigate = (path: string) => void

const SIMPLE_RESULTS: Record<string, { title: string; viewPath: string; icon: ReactNode }> = {
  budget_plan: { title: 'Budget plan saved', viewPath: '/budgeting', icon: toastIcons.budget },
  credit_card_statement_control: { title: 'Statement updated', viewPath: '/accounts', icon: toastIcons.save },
  credit_card_payment: { title: 'Payment recorded', viewPath: '/accounts', icon: toastIcons.save },
  account_reconciliation: {
    title: 'Account balance reconciled',
    viewPath: '/accounts',
    icon: toastIcons.sync,
  },
  create_installment: {
    title: 'Installment plan added',
    viewPath: '/installments',
    icon: toastIcons.add,
  },
  create_subscription: {
    title: 'Subscription added',
    viewPath: '/subscriptions',
    icon: toastIcons.add,
  },
  subscription_change: {
    title: 'Subscription updated',
    viewPath: '/subscriptions',
    icon: toastIcons.edit,
  },
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function categoryAction(item: ProposalItemView): string {
  return String(record(item.current_revision.payload.change).action ?? '')
}

function categoryPath(item: ProposalItemView): string | null {
  const details = item.current_revision.details
  const category = record(categoryAction(item) === 'delete' ? details.before : details.after)
  return text(category.full_path) ?? text(category.name)
}

function proposalToastContent(group: ProposalGroupView): {
  title: string
  icon: ReactNode
  description?: string
  viewPath?: string
  accountId?: string
} {
  const item = group.items[0]
  if (group.kind === 'account_change' && item) {
    const action = item.current_revision.payload.action
    return {
      title:
        action === 'create' ? 'Card added' : action === 'delete' ? 'Card removed' : 'Card updated',
      icon:
        action === 'create'
          ? toastIcons.add
          : action === 'delete'
            ? toastIcons.delete
            : toastIcons.edit,
      description: text(item.current_revision.details.account_name) ?? undefined,
      accountId:
        action === 'delete'
          ? undefined
          : (text(record(record(item.execution_result).account).id) ??
            text(item.current_revision.payload.account_id) ??
            undefined),
    }
  }
  if (group.kind === 'category_change') {
    const action = item ? categoryAction(item) : ''
    return {
      title:
        action === 'create'
          ? 'Category added'
          : action === 'delete'
            ? 'Category removed'
            : 'Category updated',
      icon:
        action === 'create'
          ? toastIcons.add
          : action === 'delete'
            ? toastIcons.delete
            : toastIcons.edit,
      description: item ? (categoryPath(item) ?? undefined) : undefined,
      viewPath: '/categories',
    }
  }
  if (group.kind === 'transaction_batch') {
    const single = group.items.length === 1 ? item : null
    return {
      title: single ? 'Transaction added' : 'Transactions posted',
      icon: toastIcons.addTransaction,
      description: single
        ? (text(single.current_revision.payload.description) ?? undefined)
        : undefined,
      viewPath: single ? transactionViewPath(single) : '/transactions',
    }
  }
  if (group.kind === 'transaction_change') {
    return {
      title: 'Transaction updated',
      icon: toastIcons.edit,
      description: item
        ? (text(record(item.current_revision.details.after).description) ?? undefined)
        : undefined,
      viewPath: item ? transactionViewPath(item) : '/transactions',
    }
  }
  if (group.kind.startsWith('goal_')) {
    return {
      title:
        item?.action_type === 'create_goal'
          ? 'Goal created'
          : item?.action_type === 'archive_goal'
            ? 'Goal archived'
            : 'Goal updated',
      icon:
        item?.action_type === 'create_goal'
          ? toastIcons.add
          : item?.action_type === 'archive_goal'
            ? toastIcons.archive
            : toastIcons.edit,
      viewPath: '/goals',
    }
  }
  return (
    SIMPLE_RESULTS[group.kind] ?? {
      title: 'Proposal approved',
      icon: toastIcons.verify,
      description: text(group.title) ?? undefined,
    }
  )
}

function transactionViewPath(item: ProposalItemView): string {
  const resultId = text(record(record(item.execution_result).transaction).id)
  const id = resultId ?? text(item.current_revision.payload.transaction_id)
  return id ? `/transactions?transaction_id=${encodeURIComponent(id)}` : '/transactions'
}

function undoAction(group: ProposalGroupView): {
  undo: () => Promise<void>
  label: string
} | null {
  if (group.status !== 'approved' || group.items.length !== 1) return null
  const item = group.items[0]
  if (item.status !== 'approved') return null
  const result = record(item.execution_result)

  if (group.kind === 'category_change' && categoryAction(item) === 'create') {
    const id = text(record(result.category).id)
    return id
      ? {
          undo: async () => {
            await deleteCategory(id)
          },
          label: 'Category addition undone',
        }
      : null
  }
  if (group.kind === 'transaction_batch' && item.action_type === 'create_transaction') {
    const transaction = record(result.transaction)
    const id = text(transaction.id)
    const revision = text(transaction.journal_entry_id)
    return id && revision
      ? {
          undo: () => undoCreatedTransaction(id, revision),
          label: 'Transaction addition undone',
        }
      : null
  }
  if (group.kind === 'transaction_change' && item.action_type === 'revise_transaction') {
    const transaction = record(result.transaction)
    const id = text(transaction.id)
    const revision = text(transaction.journal_entry_id)
    const details = item.current_revision.details
    const before = record(details.before)
    const changed = details.changed_fields
    if (!id || !revision || !Array.isArray(changed) || !changed.length) return null
    if (!changed.every((field): field is string => typeof field === 'string' && field in before)) {
      return null
    }
    return {
      undo: () => undoUpdatedTransaction(id, revision, before, changed),
      label: 'Transaction update undone',
    }
  }
  return null
}

export function showApprovedProposalToast(
  group: ProposalGroupView,
  navigate: Navigate,
  queryClient: QueryClient,
  openAccount?: (accountId: string) => Promise<void>
): void {
  const content = proposalToastContent(group)
  const undo = undoAction(group)
  const viewPath = content.viewPath
  const accountId = content.accountId
  const hasView = Boolean(viewPath || (accountId && openAccount))
  let undoing = false
  const toastId = toast.success(content.title, {
    icon: content.icon,
    description: content.description,
    duration: hasView || undo ? 5_000 : undefined,
    action: hasView ? (
      <Button
        size="xs"
        className={undo ? undefined : 'ml-auto'}
        onClick={() => {
          if (accountId && openAccount) {
            void openAccount(accountId)
              .then(() => toast.dismiss(toastId))
              .catch(() => {
                toast.error('Unable to open account. Please try again.')
              })
          } else if (viewPath) {
            toast.dismiss(toastId)
            navigate(viewPath)
          }
        }}
      >
        View
      </Button>
    ) : undefined,
    cancel: undo ? (
      <Button
        size="xs"
        variant="outline"
        className="ml-auto"
        onClick={() => {
          if (undoing) return
          undoing = true
          void undo
            .undo()
            .then(() => {
              toast.dismiss(toastId)
              void invalidateLedgerDerivedQueries(queryClient).catch(() => {
                toast.warning('Undo succeeded; reload to refresh the ledger.')
              })
              toast.success(undo.label, { icon: toastIcons.undo })
            })
            .catch((error) => {
              toast.dismiss(toastId)
              toast.error('Could not undo', {
                description: error instanceof Error ? error.message : 'Please try again.',
              })
            })
        }}
      >
        Undo
      </Button>
    ) : undefined,
  })
}
