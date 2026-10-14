import { TransactionChangeProposal } from './transaction/change'
import { CategoryProposal } from './category'
import { proposalSheets } from '@/components/ledger-spreadsheet/model'
import { flushLedgerEditor } from '@/components/ledger-spreadsheet/pendingEdits'
import {
  Fragment,
  type ReactNode,
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { createPortal } from 'react-dom'

import { useTransactionAccounts } from '@/components/transactions/api'
import { buildCategoryTree } from '@/components/transactions/categoryUi'
import type {
  TransactionAccounts,
  CategoryOption,
  TransactionType,
} from '@/components/transactions/types'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { VestryCard } from '@/components/ui/VestryCard'
import {
  VESTRY_DECISION_VISIBLE_MS,
  VestryDecisionPill,
  VestryDecisionRequest,
} from '@/components/ui/VestryDecisionBar'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import type { BusinessTagsPayload } from '@/shared/businessTags'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import {
  BalanceScaleIcon,
  CreditCardChangeIcon,
  Layers01Icon,
  Target02Icon,
  TransactionIcon,
  RepeatIcon,
} from '@hugeicons/core-free-icons'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import type { ProposalItemView } from '../proposals/types'
import { AccountReconciliationProposalStack } from './accountReconciliation'
import { LedgerHistoryRepairProposal } from './LedgerHistoryRepairProposal'
import { AccountChangeProposal } from './accountChange'
import type { BudgetPlanScope } from './budgetPlan'
import { BudgetPlanCarousel } from './budgetPlan/BudgetPlanCarousel'
import { CreditCardPaymentProposal } from './creditCardPayment'
import { StatementControlProposal } from './statementControl'
import { renderGoalCard } from './goal'
import { renderInstallmentCard } from './installment'
import { itemRequiresBudgetTag, proposalMissingBudgetTag } from './shared/businessTags'
import type { ProposalLedgerDraftCtx } from './shared/controls'
import { buildEditPatch, initialDraftValueForField } from './shared/drafts'
import { editableFieldsForItem } from './shared/fieldConfig'
import { asRecord } from './shared/formatters'
import { ProposalStatusPill, proposalItemStatus } from './shared/ProposalStatusPill'
import type { DraftValue } from './shared/types'
import { renderSubscriptionCard } from './subscription'
import { buildSubscriptionDisplayModel } from './subscription/displayModel'
import { subscriptionDecisionSummary } from './subscription/decisionSummary'
import { ProposalCardCarousel } from './shared/ProposalCardCarousel'
import {
  type InvoiceCurrencyTotal,
  type InvoiceSectionSubtotal,
  TransactionProposalTable,
  buildInvoiceLineMeta,
  groupInvoiceLinesByDirectionalSection,
} from './transaction'
import type { ProposalCardProps } from './types'

export type ToolPermissionCardLookupData = {
  /** Explicit timezone for offline previews; live cards use the actor profile. */
  timezone?: string
  accountsData?: TransactionAccounts
  categories?: CategoryOption[]
  businessTagsData?: BusinessTagsPayload
}

const ToolPermissionCardLookupDataContext = createContext<ToolPermissionCardLookupData | null>(null)

export function ToolPermissionCardLookupDataProvider({
  children,
  value,
}: {
  children: ReactNode
  value: ToolPermissionCardLookupData
}) {
  return (
    <ToolPermissionCardLookupDataContext.Provider value={value}>
      {children}
    </ToolPermissionCardLookupDataContext.Provider>
  )
}

const transactionCategoryBucket = (txnType: string): 'income' | 'expense' =>
  String(txnType ?? '')
    .trim()
    .toLowerCase() === 'income'
    ? 'income'
    : 'expense'

function categoryDecisionText(item: ProposalItemView): string | null {
  const change = asRecord(item.current_revision.payload.change)
  const details = item.current_revision.details
  const category = asRecord(change.action === 'delete' ? details.before : details.after)
  const path = category.full_path ?? category.name
  if (typeof path !== 'string' || !path.trim()) return null
  const action =
    change.action === 'create' ? 'Add' : change.action === 'delete' ? 'Remove' : 'Update'
  return `${action}: ${path.trim()}`
}

export function useProposalGroupController({
  proposalGroup,
  messageId,
  canAct,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onRejectProposalGroupItem,
  onEditProposalGroupItem,
}: ProposalCardProps) {
  const lookupData = useContext(ToolPermissionCardLookupDataContext)
  const profileTimezone = lookupData?.timezone ?? getActiveProfileTimezone()
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const [pendingBudgetItemId, setPendingBudgetItemId] = useState<string | null>(null)
  const [pendingBudgetAction, setPendingBudgetAction] = useState<'approve' | 'reject' | null>(null)
  const [editingItemId, setEditingItemId] = useState<string | null>(null)
  const [draftValues, setDraftValues] = useState<Record<string, DraftValue>>({})
  const [initialDraftValues, setInitialDraftValues] = useState<Record<string, DraftValue>>({})
  const [savingEdit, setSavingEdit] = useState(false)
  const [installmentPolicyTogglePending, setInstallmentPolicyTogglePending] = useState<{
    itemId: string
    key: string
  } | null>(null)
  const [decisionOutcome, setDecisionOutcome] = useState<'approved' | 'rejected' | null>(null)

  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const invoiceLines = useMemo(
    () => items.map((item) => ({ item, line: buildInvoiceLineMeta(item) })),
    [items]
  )
  const isPendingGroup =
    proposalGroup.status === 'pending' || proposalGroup.status === 'partially_approved'
  const isInstallmentGroup = proposalGroup.kind === 'create_installment'
  const isBudgetPlanGroup = proposalGroup.kind === 'budget_plan'
  const isGoalGroup =
    proposalGroup.kind === 'goal_definition' ||
    proposalGroup.kind === 'goal_lifecycle' ||
    proposalGroup.kind === 'goal_funding_binding' ||
    proposalGroup.kind === 'goal_funds' ||
    proposalGroup.kind === 'goal_archive'
  const isSubscriptionGroup =
    proposalGroup.kind === 'subscription_change' || proposalGroup.kind === 'create_subscription'
  const isTransactionGroup =
    proposalGroup.kind === 'transaction_batch' || proposalGroup.kind === 'transaction_change'
  const isCreditCardPaymentGroup = proposalGroup.kind === 'credit_card_payment'
  const isStatementControlGroup = proposalGroup.kind === 'credit_card_statement_control'
  const isAccountReconciliationGroup = proposalGroup.kind === 'account_reconciliation'
  const isAccountChangeGroup = proposalGroup.kind === 'account_change'
  const hasPendingItems = items.some((item) => item.status === 'pending')
  const canEdit = canAct && isPendingGroup && !!onEditProposalGroupItem
  const groupApproveLabel = items.length > 1 ? 'Approve all' : 'Approve'
  const groupRejectLabel = items.length > 1 ? 'Reject all' : 'Reject'

  const previousDecision = useRef({ groupId: proposalGroup.group_id, status: proposalGroup.status })
  useEffect(() => {
    const previous = previousDecision.current
    previousDecision.current = { groupId: proposalGroup.group_id, status: proposalGroup.status }
    if (previous.groupId !== proposalGroup.group_id) {
      setDecisionOutcome(null)
    } else if (previous.status !== proposalGroup.status) {
      setDecisionOutcome(
        proposalGroup.status === 'approved' || proposalGroup.status === 'rejected'
          ? proposalGroup.status
          : null
      )
    }
  }, [proposalGroup.group_id, proposalGroup.status])

  useEffect(() => {
    if (!decisionOutcome) return
    const timeoutId = window.setTimeout(() => setDecisionOutcome(null), VESTRY_DECISION_VISIBLE_MS)
    return () => window.clearTimeout(timeoutId)
  }, [decisionOutcome])

  const startEdit = (item: ProposalItemView) => {
    const nextDraftEntries = editableFieldsForItem(item).map(
      (field) => [field.key, initialDraftValueForField(item, field)] as const
    )
    const nextDraft = Object.fromEntries(nextDraftEntries)
    setEditingItemId(item.item_id)
    setDraftValues(nextDraft)
    setInitialDraftValues(nextDraft)
  }

  const cancelEdit = () => {
    setEditingItemId(null)
    setDraftValues({})
    setInitialDraftValues({})
  }

  const toggleInstallmentPolicyField = async (item: ProposalItemView, fieldKey: string) => {
    if (
      !onEditProposalGroupItem ||
      savingEdit ||
      installmentPolicyTogglePending !== null ||
      pendingAction !== null
    ) {
      return
    }
    if (!canEdit || item.status !== 'pending') {
      return
    }
    if (!editableFieldsForItem(item).some((f) => f.key === fieldKey)) {
      return
    }
    const payload = item.current_revision.payload as Record<string, unknown>
    const next = !payload[fieldKey]
    setInstallmentPolicyTogglePending({ itemId: item.item_id, key: fieldKey })
    try {
      await onEditProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        { [fieldKey]: next }
      )
    } finally {
      setInstallmentPolicyTogglePending(null)
    }
  }

  const saveEdit = async (item: ProposalItemView) => {
    if (!onEditProposalGroupItem || savingEdit || installmentPolicyTogglePending !== null) {
      return
    }
    if (item.item_id === editingItemId && editingItemMissingRequiredTag) {
      return
    }
    const patch = buildEditPatch(item, draftValues, initialDraftValues)
    if (!patch) {
      cancelEdit()
      return
    }

    setSavingEdit(true)
    try {
      await onEditProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        patch
      )
      cancelEdit()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not save the edit.')
    } finally {
      setSavingEdit(false)
    }
  }

  const patchTransactionChange = async (item: ProposalItemView, patch: Record<string, unknown>) => {
    if (
      !canEdit ||
      item.status !== 'pending' ||
      savingEdit ||
      pendingAction ||
      !onEditProposalGroupItem
    ) return
    setSavingEdit(true)
    try {
      await onEditProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        { patch }
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not save the edit.')
    } finally {
      setSavingEdit(false)
    }
  }

  const handleGroupDecision = async (approved: boolean) => {
    if (
      !canAct ||
      pendingAction !== null ||
      savingEdit ||
      installmentPolicyTogglePending !== null
    ) {
      return
    }
    if (approved && (hasMissingRequiredTags || editingItemId !== null)) {
      return
    }
    const handler = approved ? onApproveProposalGroup : onRejectProposalGroup
    if (!handler) {
      return
    }

    setPendingAction(approved ? 'approve' : 'reject')
    try {
      let version = proposalGroup.version
      if (approved) {
        try {
          version = await flushLedgerEditor(proposalGroup.group_id, version)
        } catch {
          // The workbook owns the save-error toast and its retry/discard actions.
          return
        }
      }
      await handler(messageId, proposalGroup.group_id, version)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not complete this action.')
    } finally {
      setPendingAction(null)
    }
  }

  const handleBudgetPlanApprove = async (
    item: ProposalItemView,
    scope: Exclude<BudgetPlanScope, ''>
  ) => {
    if (
      !canAct ||
      pendingAction !== null ||
      pendingBudgetItemId !== null ||
      savingEdit ||
      item.status !== 'pending' ||
      !onApproveProposalGroupItem
    ) {
      return
    }
    setPendingBudgetItemId(item.item_id)
    setPendingBudgetAction('approve')
    try {
      await onApproveProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version,
        { scope },
        true
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not complete this action.')
    } finally {
      setPendingBudgetItemId(null)
      setPendingBudgetAction(null)
    }
  }

  const handleBudgetPlanReject = async (item: ProposalItemView) => {
    if (
      !canAct ||
      pendingAction !== null ||
      pendingBudgetItemId !== null ||
      savingEdit ||
      item.status !== 'pending' ||
      !onRejectProposalGroupItem
    ) {
      return
    }
    setPendingBudgetItemId(item.item_id)
    setPendingBudgetAction('reject')
    try {
      await onRejectProposalGroupItem(
        messageId,
        proposalGroup.group_id,
        item.item_id,
        proposalGroup.version
      )
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not complete this action.')
    } finally {
      setPendingBudgetItemId(null)
      setPendingBudgetAction(null)
    }
  }

  const invoiceDate =
    typeof proposalGroup.created_at === 'string' && proposalGroup.created_at.trim().length > 0
      ? new Date(proposalGroup.created_at).toLocaleDateString(undefined, {
          dateStyle: 'medium',
          timeZone: profileTimezone,
        })
      : null
  const invoiceCurrencyTotals = useMemo((): InvoiceCurrencyTotal[] => {
    if (invoiceLines.length === 0) {
      return []
    }
    const totals = new Map<string, InvoiceCurrencyTotal>()
    for (const { line } of invoiceLines) {
      if (line.amountNumeric === null || line.currency === null) {
        return []
      }
      const current = totals.get(line.currency) ?? {
        currency: line.currency,
        sum: 0,
        income: 0,
        expense: 0,
      }
      current.sum += line.amountNumeric
      if (line.transactionType === 'income') {
        current.income += line.amountNumeric
      } else if (line.transactionType === 'expense') {
        current.expense += line.amountNumeric
      }
      totals.set(line.currency, current)
    }
    return Array.from(totals.values())
  }, [invoiceLines])
  const invoiceTotals = useMemo(() => {
    if (invoiceCurrencyTotals.length !== 1) {
      return null
    }
    const [total] = invoiceCurrencyTotals
    const supportsDirectionalSummary = total.sum === total.income + total.expense
    return {
      sum: total.sum,
      income: total.income,
      expense: total.expense,
      net: total.income - total.expense,
      currency: total.currency,
      showDirectionalSummary: supportsDirectionalSummary && total.income > 0 && total.expense > 0,
    }
  }, [invoiceCurrencyTotals])
  const visibleInvoiceLines = useMemo(
    () =>
      invoiceTotals?.showDirectionalSummary
        ? groupInvoiceLinesByDirectionalSection(invoiceLines)
        : invoiceLines,
    [invoiceLines, invoiceTotals]
  )
  const invoiceSectionSubtotals = useMemo(() => {
    const subtotals = new Map<number, InvoiceSectionSubtotal>()
    if (!invoiceTotals?.showDirectionalSummary || !invoiceTotals.currency) {
      return subtotals
    }

    const lastIndexByType = new Map<'income' | 'expense', number>()
    let income = 0
    let expense = 0

    visibleInvoiceLines.forEach(({ line }, index) => {
      if (line.amountNumeric === null) {
        return
      }
      if (line.transactionType === 'income') {
        income += line.amountNumeric
        lastIndexByType.set('income', index)
      } else if (line.transactionType === 'expense') {
        expense += line.amountNumeric
        lastIndexByType.set('expense', index)
      }
    })

    const incomeIndex = lastIndexByType.get('income')
    if (incomeIndex !== undefined) {
      subtotals.set(incomeIndex, {
        transactionType: 'income',
        amount: income,
        currency: invoiceTotals.currency,
      })
    }
    const expenseIndex = lastIndexByType.get('expense')
    if (expenseIndex !== undefined) {
      subtotals.set(expenseIndex, {
        transactionType: 'expense',
        amount: expense,
        currency: invoiceTotals.currency,
      })
    }

    return subtotals
  }, [visibleInvoiceLines, invoiceTotals])

  const editingItem = useMemo(
    () => (editingItemId ? (items.find((i) => i.item_id === editingItemId) ?? null) : null),
    [items, editingItemId]
  )

  const ledgerEditActive =
    Boolean(editingItemId) && editingItem?.action_type === 'create_transaction'
  const installmentLedgerEditActive =
    Boolean(editingItemId) && editingItem?.action_type === 'create_installment'
  const subscriptionLedgerEditActive =
    Boolean(editingItemId) &&
    (editingItem?.action_type === 'create_subscription' ||
      editingItem?.action_type === 'update_subscription')
  const ledgerLookupActive =
    isTransactionGroup ||
    isSubscriptionGroup ||
    ledgerEditActive ||
    installmentLedgerEditActive ||
    subscriptionLedgerEditActive ||
    isInstallmentGroup
  const categoryLookupActive =
    ledgerLookupActive || isBudgetPlanGroup || proposalGroup.kind === 'category_change'

  const draftTxnType = useMemo((): TransactionType => {
    if (editingItem?.action_type === 'category_change') {
      const after = editingItem.current_revision.details.after as { type?: string } | undefined
      return (draftValues.category_type ?? after?.type) === 'income' ? 'income' : 'expense'
    }
    if (installmentLedgerEditActive || !ledgerEditActive || !editingItem) {
      return 'expense'
    }
    const fromDraft = String(draftValues.type ?? '')
      .trim()
      .toLowerCase()
    if (fromDraft === 'income' || fromDraft === 'transfer' || fromDraft === 'expense') {
      return fromDraft
    }
    const payload = editingItem.current_revision.payload as Record<string, unknown>
    const fromPayload = String(payload.type ?? 'expense')
      .trim()
      .toLowerCase()
    if (fromPayload === 'income' || fromPayload === 'transfer') {
      return fromPayload
    }
    return 'expense'
  }, [
    installmentLedgerEditActive,
    ledgerEditActive,
    editingItem,
    draftValues.type,
    draftValues.category_type,
  ])

  const { data: queriedAccountsData } = useTransactionAccounts({
    enabled: ledgerLookupActive && !lookupData?.accountsData,
  })
  const accountsData = lookupData?.accountsData ?? queriedAccountsData
  const { data: categoriesRes } = useListCategoriesCategoriesGet({
    query: { enabled: categoryLookupActive && !lookupData?.categories },
  })
  const { data: queriedBusinessTagsData } = useTransactionBusinessTags({
    enabled: !lookupData?.businessTagsData,
  })
  const businessTagsData = lookupData?.businessTagsData ?? queriedBusinessTagsData

  const categories = useMemo((): CategoryOption[] => {
    if (lookupData?.categories) {
      return lookupData.categories
    }
    if (
      categoriesRes &&
      'items' in categoriesRes &&
      Array.isArray((categoriesRes as { items: unknown }).items)
    ) {
      return (categoriesRes as { items: CategoryOption[] }).items
    }
    return []
  }, [categoriesRes, lookupData?.categories])

  const categoryOptions = useMemo(() => {
    if (!categoryLookupActive) {
      return []
    }
    const { categoryById } = buildCategoryTree(categories, draftTxnType)
    return Array.from(categoryById.values()).sort((a, b) =>
      (a.full_path ?? a.name).localeCompare(b.full_path ?? b.name, 'zh-Hans')
    )
  }, [categoryLookupActive, categories, draftTxnType])

  const categoryLabelById = useMemo(() => {
    return new Map(
      categoryOptions.map((category) => [
        category.id,
        (category.full_path ?? category.name).trim() || category.id,
      ])
    )
  }, [categoryOptions])

  const tagOptions = useMemo(() => resolveBusinessTagOptions(businessTagsData), [businessTagsData])
  const missingRequiredTagItems = useMemo(
    () => items.filter((item) => itemRequiresBudgetTag(item, tagOptions)),
    [items, tagOptions]
  )
  const hasMissingRequiredTags = missingRequiredTagItems.length > 0
  const showProposalFooter =
    hasMissingRequiredTags ||
    (!isTransactionGroup &&
      !isCreditCardPaymentGroup && !isStatementControlGroup &&
      (Boolean(proposalGroup.summary) || !isBudgetPlanGroup))
  const editingItemMissingRequiredTag = useMemo(() => {
    if (!editingItem) return false
    return proposalMissingBudgetTag(
      editingItem.action_type,
      { type: draftTxnType, tags: draftValues.tags ?? initialDraftValues.tags },
      tagOptions
    )
  }, [draftTxnType, draftValues.tags, editingItem, initialDraftValues.tags, tagOptions])

  const proposalLedgerDraftCtx = useMemo(
    (): ProposalLedgerDraftCtx => ({
      timezone: profileTimezone,
      transactionType: draftTxnType,
      accountsData,
      categoryOptions,
      tagOptions,
    }),
    [profileTimezone, draftTxnType, accountsData, categoryOptions, tagOptions]
  )

  // Drop account IDs that are invalid for the loaded account catalogue.
  useEffect(() => {
    if (!ledgerLookupActive || !accountsData) {
      return
    }
    setDraftValues((current) => {
      let changed = false
      const next = { ...current }
      const accountKey =
        installmentLedgerEditActive || subscriptionLedgerEditActive
          ? 'account_id'
          : 'source_account_id'
      const src = String(next[accountKey] ?? '').trim()
      if (src !== '' && !accountsData.source_accounts.some((a) => a.id === src)) {
        next[accountKey] = ''
        changed = true
      }
      if (draftTxnType === 'transfer') {
        const dest = String(next.destination_account_id ?? '').trim()
        if (dest !== '' && !accountsData.destination_accounts.some((a) => a.id === dest)) {
          next.destination_account_id = ''
          changed = true
        }
      }
      return changed ? next : current
    })
  }, [
    ledgerLookupActive,
    installmentLedgerEditActive,
    subscriptionLedgerEditActive,
    draftTxnType,
    accountsData,
  ])

  // When the category tree changes (e.g. income ↔ expense), clear orphan category_id so the
  // select is not stuck on the synthetic "Current value" row.
  useEffect(() => {
    if (!ledgerLookupActive) {
      return
    }
    if (categoryOptions.length === 0) {
      return
    }
    setDraftValues((current) => {
      const cat = String(current.category_id ?? '').trim()
      if (cat === '' || categoryOptions.some((c) => c.id === cat)) {
        return current
      }
      return { ...current, category_id: '' }
    })
  }, [ledgerLookupActive, categoryOptions])

  return {
    proposalGroup,
    canAct,
    onApproveProposalGroup,
    onApproveProposalGroupItem,
    onRejectProposalGroup,
    onRejectProposalGroupItem,
    onEditProposalGroupItem,
    pendingAction,
    pendingBudgetItemId,
    pendingBudgetAction,
    editingItemId,
    draftValues,
    setDraftValues,
    savingEdit,
    installmentPolicyTogglePending,
    items,
    invoiceLines,
    isPendingGroup,
    isInstallmentGroup,
    isBudgetPlanGroup,
    isGoalGroup,
    isSubscriptionGroup,
    isTransactionGroup,
    isCreditCardPaymentGroup,
    isStatementControlGroup,
    isAccountReconciliationGroup,
    isAccountChangeGroup,
    decisionOutcome,
    hasPendingItems,
    canEdit,
    groupApproveLabel,
    groupRejectLabel,
    startEdit,
    cancelEdit,
    toggleInstallmentPolicyField,
    saveEdit,
    patchTransactionChange,
    handleGroupDecision,
    handleBudgetPlanApprove,
    handleBudgetPlanReject,
    invoiceDate,
    invoiceTotals,
    invoiceCurrencyTotals,
    visibleInvoiceLines,
    invoiceSectionSubtotals,
    editingItem,
    ledgerEditActive,
    installmentLedgerEditActive,
    subscriptionLedgerEditActive,
    ledgerLookupActive,
    categoryLookupActive,
    draftTxnType,
    accountsData,
    categoriesRes,
    businessTagsData,
    categories,
    categoryOptions,
    categoryLabelById,
    tagOptions,
    missingRequiredTagItems,
    hasMissingRequiredTags,
    showProposalFooter,
    editingItemMissingRequiredTag,
    proposalLedgerDraftCtx,
  }
}

export const ProposalGroupCard = (props: ProposalCardProps) => {
  const sheets = proposalSheets([props.proposalGroup])
  const hasSpreadsheet =
    sheets.reduce((count, sheet) => count + sheet.items.length, 0) === props.proposalGroup.items.length
  return (
    <ProposalGroupCardContent
      {...props}
      attachmentOnly={hasSpreadsheet && props.proposalGroup.items.length >= 20}
    />
  )
}

const ProposalGroupCardContent = (props: ProposalCardProps & { attachmentOnly?: boolean }) => {
  const controller = useProposalGroupController(props)
  const prefersReducedMotion = useReducedMotion()
  const compactTransactionTable = Boolean(props.compactTransactionTable)
  const {
    proposalGroup,
    canAct,
    onApproveProposalGroup,
    onApproveProposalGroupItem,
    onRejectProposalGroup,
    onRejectProposalGroupItem,
    onEditProposalGroupItem,
    pendingAction,
    pendingBudgetItemId,
    pendingBudgetAction,
    editingItemId,
    draftValues,
    setDraftValues,
    savingEdit,
    installmentPolicyTogglePending,
    items,
    isPendingGroup,
    isInstallmentGroup,
    isBudgetPlanGroup,
    isGoalGroup,
    isSubscriptionGroup,
    isTransactionGroup,
    isCreditCardPaymentGroup,
    isStatementControlGroup,
    isAccountReconciliationGroup,
    isAccountChangeGroup,
    decisionOutcome,
    hasPendingItems,
    canEdit,
    groupApproveLabel,
    groupRejectLabel,
    startEdit,
    cancelEdit,
    toggleInstallmentPolicyField,
    saveEdit,
    patchTransactionChange,
    handleGroupDecision,
    handleBudgetPlanApprove,
    handleBudgetPlanReject,
    invoiceDate,
    invoiceTotals,
    invoiceCurrencyTotals,
    visibleInvoiceLines,
    invoiceSectionSubtotals,
    categoryLabelById,
    hasMissingRequiredTags,
    showProposalFooter,
    editingItemMissingRequiredTag,
    proposalLedgerDraftCtx,
  } = controller

  const StatementProposal = isStatementControlGroup ? StatementControlProposal : CreditCardPaymentProposal
  const isCategoryGroup = proposalGroup.kind === 'category_change'
  const hasProposalHeader = !(
    props.attachmentOnly ||
    isCreditCardPaymentGroup ||
    isStatementControlGroup ||
    isBudgetPlanGroup ||
    isInstallmentGroup ||
    isGoalGroup ||
    isAccountReconciliationGroup ||
    isAccountChangeGroup ||
    isCategoryGroup ||
    isSubscriptionGroup
  )
  const pendingCategoryItems = items.filter((item) => item.status === 'pending')
  const renderItemStatus = (item: ProposalItemView) => {
    const status = proposalItemStatus(item.status, proposalGroup.status)
    return status === 'pending' ? undefined : <ProposalStatusPill status={status} />
  }
  const pendingCategoryDescriptions = pendingCategoryItems.map(categoryDecisionText)
  const categoryDecisionSummary = pendingCategoryDescriptions.every(Boolean)
    ? pendingCategoryDescriptions.join(' · ')
    : `${pendingCategoryItems.length} category ${pendingCategoryItems.length === 1 ? 'change' : 'changes'}`
  const subscriptionDecision = isSubscriptionGroup
    ? subscriptionDecisionSummary(items, proposalLedgerDraftCtx.accountsData?.source_accounts ?? [])
    : null
  const decisionControl = (
    <AnimatePresence mode="wait">
      {decisionOutcome === null && isPendingGroup && hasPendingItems ? (
        <motion.div
          key={`${proposalGroup.kind}-request`}
          initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
          transition={{
            duration: prefersReducedMotion ? 0.12 : 0.2,
            ease: 'easeInOut',
          }}
          className="mt-2 w-full"
        >
          <VestryDecisionRequest
            icon={
              isCategoryGroup
                ? Layers01Icon
                : isSubscriptionGroup
                  ? RepeatIcon
                : isAccountReconciliationGroup
                  ? BalanceScaleIcon
                  : isGoalGroup
                    ? Target02Icon
                    : isInstallmentGroup || isCreditCardPaymentGroup || isStatementControlGroup
                      ? CreditCardChangeIcon
                      : TransactionIcon
            }
            iconLabel={
              isCategoryGroup
                ? 'Categories'
                : isSubscriptionGroup
                  ? 'Subscription'
                : isAccountReconciliationGroup
                  ? 'Account reconciliation'
                  : isGoalGroup
                    ? 'Goal'
                    : isCreditCardPaymentGroup
                      ? 'Credit-card payment'
                      : isInstallmentGroup
                        ? 'Installments'
                        : isTransactionGroup
                          ? 'Transactions'
                          : 'Proposal'
            }
            message={
              isCategoryGroup
                ? 'Vestry would like to update your categories.'
                : subscriptionDecision
                  ? subscriptionDecision.message
                : isAccountReconciliationGroup
                  ? 'Vestry would like to reconcile this account balance.'
                  : isGoalGroup
                    ? 'Vestry would like to create this Goal.'
                    : isCreditCardPaymentGroup
                      ? 'Vestry would like to pay this credit-card statement.'
                      : isInstallmentGroup
                        ? `Vestry would like to create ${items.length} installment ${items.length === 1 ? 'plan' : 'plans'}.`
                        : isTransactionGroup
                          ? proposalGroup.kind === 'transaction_change'
                            ? 'Vestry would like to update this transaction.'
                            : `Vestry would like to write ${items.length} ${items.length === 1 ? 'transaction' : 'transactions'}.`
                          : 'Vestry would like to apply this proposal.'
            }
            secondaryText={subscriptionDecision ? subscriptionDecision.detail : isCategoryGroup ? categoryDecisionSummary : proposalGroup.title}
            ariaLabel={subscriptionDecision ? `${subscriptionDecision.message}${subscriptionDecision.detail ? ` · ${subscriptionDecision.detail}` : ''}` : undefined}
            pendingAction={pendingAction}
            rejectLabel={subscriptionDecision?.count === 1 ? 'Reject' : groupRejectLabel}
            approveLabel={subscriptionDecision?.count === 1 ? 'Approve' : groupApproveLabel}
            rejectDisabled={
              !canAct ||
              savingEdit ||
              installmentPolicyTogglePending !== null ||
              !onRejectProposalGroup
            }
            approveDisabled={
              !canAct ||
              savingEdit ||
              installmentPolicyTogglePending !== null ||
              hasMissingRequiredTags ||
              editingItemId !== null ||
              !onApproveProposalGroup
            }
            onDecision={(approved) => {
              void handleGroupDecision(approved)
            }}
          />
        </motion.div>
      ) : !props.attachmentOnly && (decisionOutcome === 'approved' || decisionOutcome === 'rejected') ? (
        <motion.div
          key={decisionOutcome}
          initial={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.98 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
          transition={{
            duration: prefersReducedMotion ? 0.12 : 0.2,
            ease: 'easeInOut',
          }}
          className="mx-auto mt-2 w-fit"
        >
          <VestryDecisionPill
            outcome={decisionOutcome === 'approved' ? 'authorized' : 'declined'}
            authorizedLabel="Approved"
            declinedLabel="Rejected"
          />
        </motion.div>
      ) : null}
    </AnimatePresence>
  )

  const renderDetails = () => {
    if (props.attachmentOnly || props.hideDetails) return null

    // The carousel owns scenario selection; its actions use the same composer host.
    if (isBudgetPlanGroup) {
      return (
        <div className="w-full">
          <BudgetPlanCarousel
            items={items}
            decisionContainer={props.decisionContainer}
            approveScenario={handleBudgetPlanApprove}
            rejectScenario={handleBudgetPlanReject}
            pendingItemId={pendingBudgetItemId}
            pendingItemAction={pendingBudgetAction}
            canApproveItem={canAct && isPendingGroup && Boolean(onApproveProposalGroupItem)}
            canRejectItem={canAct && isPendingGroup && Boolean(onRejectProposalGroupItem)}
            categoryLabelById={categoryLabelById}
            allocationPalette={props.budgetAllocationPalette}
            groupStatus={proposalGroup.status}
          />
        </div>
      )
    }

    if (isSubscriptionGroup) {
      return (
        <ProposalCardCarousel
          items={items}
          ariaLabel="Subscriptions"
          itemLabel={(item) => buildSubscriptionDisplayModel(item).name}
          navigationDisabled={editingItemId !== null}
          cardClassName="rounded-[18px] border-transparent bg-card px-6 pt-5 pb-30 shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.025),0_10px_24px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))]"
          renderItem={(item) =>
            renderSubscriptionCard(
              item,
              editingItemId === item.item_id,
              editableFieldsForItem(item),
              draftValues,
              setDraftValues,
              startEdit,
              cancelEdit,
              saveEdit,
              savingEdit,
              canEdit,
              proposalLedgerDraftCtx,
              editingItemId === item.item_id && editingItemMissingRequiredTag,
              renderItemStatus(item)
            )
          }
        />
      )
    }

    // Instalments render as standalone schedule cards — no generic Proposal shell,
    // header or memo. Terminal status stays beside the schedule title.
    if (isInstallmentGroup) {
      return (
        <div className="w-full">
          <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.025),0_10px_24px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))]">
            <CardContent className="flex flex-col gap-0 p-0">
              <div className="overflow-x-auto px-6 py-6">
                <div className="flex flex-col gap-4">
                  {items.map((item, index) => (
                    <Fragment key={item.item_id}>
                      {index > 0 ? <Separator className="my-5 bg-muted" decorative /> : null}
                      {renderInstallmentCard(
                        proposalGroup,
                        item,
                        editingItemId === item.item_id,
                        editableFieldsForItem(item),
                        draftValues,
                        setDraftValues,
                        startEdit,
                        cancelEdit,
                        saveEdit,
                        savingEdit,
                        canEdit,
                        proposalLedgerDraftCtx,
                        editingItemId === item.item_id && editingItemMissingRequiredTag,
                        installmentPolicyTogglePending,
                        canEdit && onEditProposalGroupItem
                          ? (fieldKey) => {
                              void toggleInstallmentPolicyField(item, fieldKey)
                            }
                          : undefined,
                        renderItemStatus(item)
                      )}
                    </Fragment>
                  ))}
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      )
    }

    // Goals render as standalone cards. Their decision control is docked above the
    // chat composer using the shared portal below.
    if (isGoalGroup) {
      return (
        <div className="w-full">
          <div className="flex flex-col gap-4">
            {items.map((item) => (
              <Fragment key={item.item_id}>
                <div className="rounded-2xl border border-border/70 bg-background px-5 py-5 shadow-[0_1px_2px_rgba(0,0,0,calc(0.03*var(--shadow-strength))),0_12px_28px_-12px_rgba(0,0,0,calc(0.12*var(--shadow-strength)))]">
                  {renderGoalCard(
                    item,
                    editingItemId === item.item_id,
                    editableFieldsForItem(item),
                    draftValues,
                    setDraftValues,
                    startEdit,
                    cancelEdit,
                    saveEdit,
                    savingEdit,
                    canEdit,
                    renderItemStatus(item)
                  )}
                </div>
              </Fragment>
            ))}
          </div>
        </div>
      )
    }

    if (isAccountChangeGroup) {
      return (
        <div className="flex w-full flex-col gap-4">
          {items.map((item) => <AccountChangeProposal key={item.item_id} item={item} status={proposalItemStatus(item.status, proposalGroup.status)} />)}
        </div>
      )
    }

    if (proposalGroup.kind === 'ledger_history_repair') {
      return <div className="flex w-full flex-col gap-4">
        {items.map((item) => <LedgerHistoryRepairProposal key={item.item_id} item={item} status={proposalItemStatus(item.status, proposalGroup.status)} />)}
      </div>
    }

    if (isAccountReconciliationGroup) {
      return <AccountReconciliationProposalStack groups={[proposalGroup]} />
    }

    if (proposalGroup.kind === 'category_change') {
      const rows = items.map((item) => (
        <CategoryProposal
          key={item.item_id}
          item={item}
          status={item.status === 'pending' && !isPendingGroup ? proposalGroup.status : item.status}
          editing={editingItemId === item.item_id && item.status === 'pending' && isPendingGroup}
          canEdit={canEdit && item.status === 'pending'}
          saving={savingEdit}
          values={draftValues}
          ledger={proposalLedgerDraftCtx}
          setValue={(key, value) => setDraftValues((current) => ({ ...current, [key]: value }))}
          onEdit={() => startEdit(item)}
          onCancel={cancelEdit}
          onSave={() => {
            void saveEdit(item)
          }}
        />
      ))
      return props.categoryRowsOnly ? (
        <div className="space-y-3">{rows}</div>
      ) : (
        <VestryCard padding="md" className="space-y-3">
          {rows}
        </VestryCard>
      )
    }

    if (proposalGroup.kind === 'transaction_change') {
      return (
        <VestryCard className="divide-y divide-border-soft">
          {items.map((item) => (
            <TransactionChangeProposal
              key={item.item_id}
              item={item}
              onPatch={
                canEdit && item.status === 'pending'
                  ? (patch) => patchTransactionChange(item, patch)
                  : undefined
              }
              disabled={savingEdit || pendingAction !== null}
              status={
                item.status === 'pending' && !isPendingGroup ? proposalGroup.status : item.status
              }
            />
          ))}
        </VestryCard>
      )
    }

    const proposalCard = (
      <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.025),0_10px_24px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))]">
        {hasProposalHeader ? (
          <CardHeader className="flex flex-col gap-0 p-0">
            <div className="flex items-start justify-between gap-4 px-6 pb-5 pt-6">
              <div className="flex min-w-0 flex-col gap-1">
                <CardTitle className="text-balance text-lg font-semibold leading-snug tracking-tight text-foreground">
                  Proposal
                </CardTitle>
              </div>
              {!isPendingGroup ? (
                <ProposalStatusPill status={proposalGroup.status} className="ml-auto" />
              ) : null}
            </div>
          </CardHeader>
        ) : null}

        {showProposalFooter ? (
          <CardFooter className="flex flex-col items-stretch gap-2 bg-background p-0 px-6 pb-[22px] pt-0 text-[11px] text-muted-foreground">
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              {!isTransactionGroup && proposalGroup.summary ? (
                <>
                  <p className="text-[10px] font-medium text-muted-foreground">Memo</p>
                  <p className="max-w-[58rem] text-pretty text-[12px] leading-relaxed text-secondary-text">
                    {proposalGroup.summary}
                  </p>
                </>
              ) : !isTransactionGroup ? (
                <span className="tabular-nums text-[10px] text-muted-foreground">
                  Version {proposalGroup.version}
                </span>
              ) : null}
              {hasMissingRequiredTags ? (
                <span className="text-[10px] text-muted-foreground">
                  Select a tag for each proposal before approving.
                </span>
              ) : null}
            </div>
          </CardFooter>
        ) : null}

        <CardContent className="flex flex-col gap-0 p-0">
          <div
            className={cn(
              'overflow-x-auto pb-5',
              compactTransactionTable ? 'px-4 md:px-5' : 'px-6',
              (isCreditCardPaymentGroup || isStatementControlGroup) && 'pt-6'
            )}
          >
            {isCreditCardPaymentGroup || isStatementControlGroup ? (
              <div className="flex flex-col gap-4">
                {items.map((item) => (
                  <StatementProposal
                    key={item.item_id}
                    item={item}
                    status={
                      item.status === 'pending' && !isPendingGroup ? proposalGroup.status : item.status
                    }
                  />
                ))}
              </div>
            ) : isInstallmentGroup ? (
              <div className="flex flex-col gap-4">
                {items.map((item) => (
                  <Fragment key={item.item_id}>
                    {renderInstallmentCard(
                      proposalGroup,
                      item,
                      editingItemId === item.item_id,
                      editableFieldsForItem(item),
                      draftValues,
                      setDraftValues,
                      startEdit,
                      cancelEdit,
                      saveEdit,
                      savingEdit,
                      canEdit,
                      proposalLedgerDraftCtx,
                      editingItemId === item.item_id && editingItemMissingRequiredTag,
                      installmentPolicyTogglePending,
                      canEdit && onEditProposalGroupItem
                        ? (fieldKey) => {
                            void toggleInstallmentPolicyField(item, fieldKey)
                          }
                        : undefined,
                      renderItemStatus(item)
                    )}
                  </Fragment>
                ))}
              </div>
            ) : (
              <TransactionProposalTable
                proposalGroup={proposalGroup}
                items={items}
                compact={compactTransactionTable}
                invoiceDate={invoiceDate}
                visibleInvoiceLines={visibleInvoiceLines}
                invoiceTotals={invoiceTotals}
                invoiceCurrencyTotals={invoiceCurrencyTotals}
                invoiceSectionSubtotals={invoiceSectionSubtotals}
                editingItemId={editingItemId}
                canEdit={false}
                draftValues={draftValues}
                savingEdit={savingEdit}
                editingItemMissingRequiredTag={editingItemMissingRequiredTag}
                proposalLedgerDraftCtx={proposalLedgerDraftCtx}
                startEdit={startEdit}
                cancelEdit={cancelEdit}
                saveEdit={saveEdit}
                setDraftValues={setDraftValues}
                transactionCategoryBucket={transactionCategoryBucket}
              />
            )}
          </div>
        </CardContent>
      </Card>
    )

    return proposalCard
  }

  return (
    <>
      {renderDetails()}
      {proposalGroup.automatic_approval_error && (
        <p className="mt-2 text-sm text-destructive" role="alert">{proposalGroup.automatic_approval_error}</p>
      )}
      {props.decisionContainer && !isBudgetPlanGroup && (!isAccountChangeGroup || isPendingGroup)
        ? createPortal(decisionControl, props.decisionContainer)
        : null}
    </>
  )
}
