import {
  Fragment,
  type ReactNode,
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'

import { useAccountsForType } from '@/components/transactions/api'
import { buildCategoryTree } from '@/components/transactions/categoryUi'
import type {
  AccountsForTypeResponse,
  CategoryOption,
  TransactionType,
} from '@/components/transactions/types'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import {
  VESTRY_DECISION_VISIBLE_MS,
  VestryDecisionPill,
  VestryDecisionRequest,
  VestryDecisionStatusIcon,
} from '@/components/ui/VestryDecisionBar'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { type BusinessTagsPayload, ledgerBusinessTagCoveredByOptions } from '@/shared/businessTags'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import { CreditCardChangeIcon, TransactionIcon } from '@hugeicons/core-free-icons'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import type { ProposalItemView } from '../proposals/types'
import type { BudgetPlanScope } from './budgetPlan'
import { BudgetPlanCarousel } from './budgetPlan/BudgetPlanCarousel'
import { CreditCardPaymentProposal } from './creditCardPayment'
import { renderGoalCard } from './goal'
import { renderInstallmentCard } from './installment'
import { ProposalDecisionButton, ProposalDecisionPills } from './shared/ProposalDecisionPills'
import { itemRequiresBudgetTag, normalizedTagValues } from './shared/businessTags'
import type { ProposalLedgerDraftCtx } from './shared/controls'
import { buildEditPatch, initialDraftValueForField } from './shared/drafts'
import { editableFieldsForItem } from './shared/fieldConfig'
import { proposalStatusBadgeVariant, proposalStatusLabel } from './shared/statusLabels'
import type { DraftValue } from './shared/types'
import { renderSubscriptionCard } from './subscription'
import {
  type InvoiceCurrencyTotal,
  type InvoiceSectionSubtotal,
  TransactionProposalTable,
  buildInvoiceLineMeta,
  groupInvoiceLinesByDirectionalSection,
} from './transaction'
import type { ProposalCardProps } from './types'

export type ToolPermissionCardLookupData = {
  accountsData?: AccountsForTypeResponse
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
  const profileTimezone = getActiveProfileTimezone()
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const [decisionMotionIntent, setDecisionMotionIntent] = useState<'approved' | 'rejected' | null>(
    null
  )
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
  const [compactDecisionStage, setCompactDecisionStage] = useState<
    'approved' | 'rejected' | 'dismissed' | null
  >(null)

  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const invoiceLines = useMemo(
    () => items.map((item) => ({ item, line: buildInvoiceLineMeta(item) })),
    [items]
  )
  const isPendingGroup = proposalGroup.status === 'pending'
  const isInstallmentGroup = proposalGroup.kind === 'create_installment'
  const isBudgetPlanGroup = proposalGroup.kind === 'budget_plan'
  const isGoalGroup = proposalGroup.kind === 'goal' || proposalGroup.kind === 'goal_funds'
  const isSubscriptionGroup =
    proposalGroup.kind === 'subscription_change' || proposalGroup.kind === 'create_subscription'
  const isTransactionGroup = proposalGroup.kind === 'transaction_batch'
  const isCreditCardPaymentGroup = proposalGroup.kind === 'credit_card_payment'
  const isCompactDecisionGroup =
    isTransactionGroup || isInstallmentGroup || isCreditCardPaymentGroup
  const hasPendingItems = items.some((item) => item.status === 'pending')
  const canEdit = canAct && isPendingGroup && !!onEditProposalGroupItem
  const groupApproveLabel = items.length > 1 ? 'Approve all' : 'Approve'
  const groupRejectLabel = items.length > 1 ? 'Reject all' : 'Reject'

  useEffect(() => {
    setCompactDecisionStage(null)
  }, [proposalGroup.group_id])

  useEffect(() => {
    if (compactDecisionStage !== 'approved' && compactDecisionStage !== 'rejected') return
    const timeoutId = window.setTimeout(
      () => setCompactDecisionStage('dismissed'),
      VESTRY_DECISION_VISIBLE_MS
    )

    return () => window.clearTimeout(timeoutId)
  }, [compactDecisionStage])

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
    if (approved && hasMissingRequiredTags) {
      return
    }
    const handler = approved ? onApproveProposalGroup : onRejectProposalGroup
    if (!handler) {
      return
    }

    const outcome = approved ? 'approved' : 'rejected'
    setPendingAction(approved ? 'approve' : 'reject')
    setDecisionMotionIntent(outcome)
    try {
      await handler(messageId, proposalGroup.group_id, proposalGroup.version)
      if (isCompactDecisionGroup) {
        setCompactDecisionStage(outcome)
      }
    } catch (error) {
      setDecisionMotionIntent(null)
      throw error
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
  const goalAccountLookupActive =
    isGoalGroup &&
    items.some((item) => {
      if (
        item.action_type === 'contribute_goal_funds' ||
        item.action_type === 'release_goal_funds'
      ) {
        return true
      }
      const payload = item.current_revision.payload as Record<string, unknown>
      const patch =
        payload.patch && typeof payload.patch === 'object' && !Array.isArray(payload.patch)
          ? (payload.patch as Record<string, unknown>)
          : null
      return (
        payload.kind === 'savings' ||
        Boolean(payload.savings) ||
        patch?.kind === 'savings' ||
        Boolean(patch?.savings)
      )
    })
  const categoryLookupActive = ledgerLookupActive || isBudgetPlanGroup
  const lookupData = useContext(ToolPermissionCardLookupDataContext)

  const draftTxnType = useMemo((): TransactionType => {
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
  }, [installmentLedgerEditActive, ledgerEditActive, editingItem, draftValues.type])

  const { data: queriedAccountsData } = useAccountsForType(draftTxnType, {
    enabled: (ledgerLookupActive || goalAccountLookupActive) && !lookupData?.accountsData,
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
    Boolean(proposalGroup.summary) || hasMissingRequiredTags || !isBudgetPlanGroup
  const editingItemMissingRequiredTag = useMemo(() => {
    if (!ledgerLookupActive || !editingItem) {
      return false
    }
    // Subscriptions never require a business tag at save time.
    if (subscriptionLedgerEditActive) {
      return false
    }
    if (ledgerEditActive && draftTxnType === 'transfer') {
      return false
    }
    return !normalizedTagValues(draftValues.tags ?? initialDraftValues.tags ?? '').some((tag) =>
      ledgerBusinessTagCoveredByOptions(tag, tagOptions)
    )
  }, [
    draftTxnType,
    draftValues.tags,
    editingItem,
    initialDraftValues.tags,
    ledgerEditActive,
    ledgerLookupActive,
    subscriptionLedgerEditActive,
    tagOptions,
  ])

  const proposalLedgerDraftCtx = useMemo(
    (): ProposalLedgerDraftCtx => ({
      transactionType: draftTxnType,
      accountsData,
      categoryOptions,
      tagOptions,
    }),
    [draftTxnType, accountsData, categoryOptions, tagOptions]
  )

  // Drop account IDs that are invalid for the loaded `/accounts/for-type?transaction_type=` payload.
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
    decisionMotionIntent,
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
    compactDecisionStage,
    hasPendingItems,
    canEdit,
    groupApproveLabel,
    groupRejectLabel,
    startEdit,
    cancelEdit,
    toggleInstallmentPolicyField,
    saveEdit,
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
  const controller = useProposalGroupController(props)
  const prefersReducedMotion = useReducedMotion()
  const compactTransactionTable = Boolean(props.compactTransactionTable)
  const hideActions = Boolean(props.hideActions)
  const decisionOnly = Boolean(props.decisionOnly)
  const {
    proposalGroup,
    canAct,
    onApproveProposalGroup,
    onApproveProposalGroupItem,
    onRejectProposalGroup,
    onRejectProposalGroupItem,
    onEditProposalGroupItem,
    pendingAction,
    decisionMotionIntent,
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
    compactDecisionStage,
    hasPendingItems,
    canEdit,
    groupApproveLabel,
    groupRejectLabel,
    startEdit,
    cancelEdit,
    toggleInstallmentPolicyField,
    saveEdit,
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
    accountsData,
  } = controller

  const proposalOutcomePills =
    !hideActions &&
    ((isPendingGroup && hasPendingItems) ||
      proposalGroup.status === 'approved' ||
      proposalGroup.status === 'rejected') ? (
      <ProposalDecisionPills
        animateOutcome={decisionMotionIntent === proposalGroup.status}
        outcome={
          proposalGroup.status === 'approved' || proposalGroup.status === 'rejected'
            ? proposalGroup.status
            : null
        }
        approvedContent={
          <>
            <VestryDecisionStatusIcon outcome="approved" />
            <span>Approved</span>
          </>
        }
        rejectedContent={
          <>
            <VestryDecisionStatusIcon outcome="rejected" />
            <span>Rejected</span>
          </>
        }
      >
        <ProposalDecisionButton
          type="button"
          intent="reject"
          disabled={!canAct || pendingAction !== null || savingEdit || !onRejectProposalGroup}
          aria-disabled={installmentPolicyTogglePending !== null}
          aria-busy={pendingAction === 'reject'}
          onClick={() => {
            void handleGroupDecision(false)
          }}
        >
          {pendingAction === 'reject' ? 'Rejecting…' : groupRejectLabel}
        </ProposalDecisionButton>
        <ProposalDecisionButton
          type="button"
          intent="approve"
          disabled={
            !canAct ||
            pendingAction !== null ||
            savingEdit ||
            hasMissingRequiredTags ||
            !onApproveProposalGroup
          }
          aria-disabled={installmentPolicyTogglePending !== null}
          aria-busy={pendingAction === 'approve'}
          onClick={() => {
            void handleGroupDecision(true)
          }}
        >
          {pendingAction === 'approve' ? 'Approving…' : groupApproveLabel}
        </ProposalDecisionButton>
      </ProposalDecisionPills>
    ) : null

  const compactDecisionControl =
    isTransactionGroup || isInstallmentGroup || isCreditCardPaymentGroup ? (
      <AnimatePresence mode="wait">
        {compactDecisionStage === null && isPendingGroup && hasPendingItems && !hideActions ? (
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
                isInstallmentGroup || isCreditCardPaymentGroup
                  ? CreditCardChangeIcon
                  : TransactionIcon
              }
              iconLabel={
                isCreditCardPaymentGroup
                  ? 'Credit-card payment'
                  : isInstallmentGroup
                    ? 'Installments'
                    : 'Transactions'
              }
              message={
                isCreditCardPaymentGroup
                  ? 'Vestry would like to pay this credit-card statement.'
                  : isInstallmentGroup
                    ? `Vestry would like to create ${items.length} installment ${items.length === 1 ? 'plan' : 'plans'}.`
                    : `Vestry would like to write ${items.length} ${items.length === 1 ? 'transaction' : 'transactions'}.`
              }
              pendingAction={pendingAction}
              rejectLabel={groupRejectLabel}
              approveLabel={groupApproveLabel}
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
                !onApproveProposalGroup
              }
              onDecision={(approved) => {
                void handleGroupDecision(approved)
              }}
            />
          </motion.div>
        ) : compactDecisionStage === 'approved' || compactDecisionStage === 'rejected' ? (
          <motion.div
            key={compactDecisionStage}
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
              outcome={compactDecisionStage === 'approved' ? 'authorized' : 'declined'}
              authorizedLabel="Approved"
              declinedLabel="Rejected"
            />
          </motion.div>
        ) : null}
      </AnimatePresence>
    ) : null

  if (decisionOnly && (isTransactionGroup || isInstallmentGroup || isCreditCardPaymentGroup)) {
    return compactDecisionControl
  }

  // Budget plans render as standalone stacked cards — no outer Proposal shell, header,
  // footer, or group-level approve/reject. Each scenario card owns its own scope + approve.
  if (isBudgetPlanGroup) {
    return (
      <div className="w-full">
        <BudgetPlanCarousel
          items={items}
          approveScenario={handleBudgetPlanApprove}
          rejectScenario={handleBudgetPlanReject}
          pendingItemId={pendingBudgetItemId}
          pendingItemAction={pendingBudgetAction}
          canApproveItem={
            !hideActions && canAct && isPendingGroup && Boolean(onApproveProposalGroupItem)
          }
          canRejectItem={
            !hideActions && canAct && isPendingGroup && Boolean(onRejectProposalGroupItem)
          }
          categoryLabelById={categoryLabelById}
          allocationPalette={props.budgetAllocationPalette}
        />
        {proposalGroup.status === 'approved' || proposalGroup.status === 'rejected'
          ? proposalOutcomePills
          : null}
      </div>
    )
  }

  // Instalments render as standalone schedule cards — no generic Proposal shell,
  // header, status badge, or memo. The schedule is the object under review.
  if (isInstallmentGroup) {
    return (
      <div className="w-full">
        <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
          <CardContent className="flex flex-col gap-0 p-0">
            <div className="overflow-x-auto px-6 py-6">
              <div className="flex flex-col gap-4">
                {items.map((item, index) => (
                  <Fragment key={item.item_id}>
                    {index > 0 ? <Separator className="my-5 bg-zinc-100" decorative /> : null}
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
                        : undefined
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

  // Goals render as standalone self-owned cards — no generic Proposal shell/header.
  // The card owns its memo + group-level approve/reject (single goal item per group).
  if (isGoalGroup) {
    const goalEditing = editingItemId !== null
    return (
      <div className="w-full">
        <div className="flex flex-col gap-4">
          {items.map((item, index) => (
            <Fragment key={item.item_id}>
              {index > 0 ? <Separator className="my-1 bg-zinc-100" decorative /> : null}
              <div className="rounded-2xl border border-zinc-200/70 bg-white px-5 py-5 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_12px_28px_-12px_rgba(0,0,0,0.12)]">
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
                  accountsData
                )}
                {index === items.length - 1 && !goalEditing ? (
                  <div className="mt-5 flex flex-col gap-3 border-t border-zinc-100 pt-4">
                    {proposalGroup.summary ? (
                      <p className="text-pretty text-[12px] leading-relaxed text-zinc-500">
                        {proposalGroup.summary}
                      </p>
                    ) : null}
                    {!isPendingGroup ? (
                      <div className="flex items-center justify-end">
                        <Badge
                          variant={proposalStatusBadgeVariant(proposalGroup.status)}
                          size="sm"
                          className="shrink-0"
                        >
                          {proposalStatusLabel(proposalGroup.status)}
                        </Badge>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </Fragment>
          ))}
        </div>
        {proposalOutcomePills}
      </div>
    )
  }

  const proposalCard = (
    <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
      {!isSubscriptionGroup ? (
        <CardHeader className="flex flex-col gap-0 p-0">
          <div className="flex items-start justify-between gap-4 px-6 pb-5 pt-6">
            <div className="flex min-w-0 flex-col gap-1">
              <CardTitle className="text-balance text-lg font-semibold leading-snug tracking-tight text-foreground">
                {isCreditCardPaymentGroup ? 'Credit-card payment' : 'Proposal'}
              </CardTitle>
            </div>
          </div>
        </CardHeader>
      ) : null}

      {showProposalFooter && !isSubscriptionGroup ? (
        <CardFooter className="flex flex-col items-stretch gap-2 bg-background p-0 px-6 pb-[22px] pt-0 text-[11px] text-zinc-500">
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            {proposalGroup.summary ? (
              <>
                <p className="text-[10px] font-medium text-zinc-500">Memo</p>
                <p className="max-w-[58rem] text-pretty text-[12px] leading-relaxed text-zinc-600">
                  {proposalGroup.summary}
                </p>
              </>
            ) : (
              <span className="tabular-nums text-[10px] text-zinc-500">
                Version {proposalGroup.version}
              </span>
            )}
            {hasMissingRequiredTags ? (
              <span className="text-[10px] text-zinc-500">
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
            isSubscriptionGroup && 'pb-30 pt-5'
          )}
        >
          {isCreditCardPaymentGroup ? (
            <div className="flex flex-col gap-4">
              {items.map((item) => (
                <CreditCardPaymentProposal key={item.item_id} item={item} />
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
                      : undefined
                  )}
                </Fragment>
              ))}
            </div>
          ) : isSubscriptionGroup ? (
            <div className="flex flex-col">
              {items.map((item, index) => (
                <Fragment key={item.item_id}>
                  {index > 0 ? <Separator className="my-5 bg-zinc-100" decorative /> : null}
                  {renderSubscriptionCard(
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
                    editingItemId === item.item_id && editingItemMissingRequiredTag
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

      {!hideActions &&
      !isPendingGroup &&
      isSubscriptionGroup &&
      proposalGroup.status !== 'approved' ? (
        <div className="flex items-center justify-end bg-background px-6 pb-[22px] pt-2">
          <Badge
            variant={proposalStatusBadgeVariant(proposalGroup.status)}
            size="sm"
            className="shrink-0"
          >
            {proposalStatusLabel(proposalGroup.status)}
          </Badge>
        </div>
      ) : null}
    </Card>
  )

  return (
    <div className="w-full">
      {proposalCard}
      {isTransactionGroup ? null : proposalOutcomePills}
    </div>
  )
}
