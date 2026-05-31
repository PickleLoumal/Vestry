import { Fragment, useEffect, useMemo, useState } from 'react'

import { useAccountsForType } from '@/components/transactions/api'
import { buildCategoryTree } from '@/components/transactions/categoryUi'
import type { CategoryOption, TransactionType } from '@/components/transactions/types'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { ledgerBusinessTagCoveredByOptions } from '@/shared/businessTags'
import type { ProposalItemView } from '../proposals/types'
import {
  type BudgetPlanScope,
  budgetPlanScenarioTitle,
  renderBudgetPlanScenarioCard,
} from './budgetPlan'
import { renderInstallmentCard } from './installment'
import { itemRequiresBudgetTag, normalizedTagValues } from './shared/businessTags'
import type { ProposalLedgerDraftCtx } from './shared/controls'
import { buildEditPatch, initialDraftValueForField } from './shared/drafts'
import { type InlineFactRenderCtx, renderInlineFactRefs } from './shared/factRefs'
import { editableFieldsForItem } from './shared/fieldConfig'
import { proposalStatusBadgeVariant, proposalStatusLabel } from './shared/statusLabels'
import type { DraftValue } from './shared/types'
import { renderSubscriptionCard } from './subscription'
import {
  type InvoiceSectionSubtotal,
  TransactionProposalTable,
  buildInvoiceLineMeta,
  groupInvoiceLinesByDirectionalSection,
} from './transaction'
import type { ProposalCardProps } from './types'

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
  facts = [],
  verifiedClaims = [],
  selectedFactId = null,
  onFactSelect,
  onApproveProposalGroup,
  onApproveProposalGroupItem,
  onRejectProposalGroup,
  onEditProposalGroupItem,
}: ProposalCardProps) {
  const [pendingAction, setPendingAction] = useState<'approve' | 'reject' | null>(null)
  const [pendingBudgetItemId, setPendingBudgetItemId] = useState<string | null>(null)
  const [budgetPlanScopes, setBudgetPlanScopes] = useState<Record<string, BudgetPlanScope>>({})
  const [activeBudgetItemId, setActiveBudgetItemId] = useState<string | null>(null)
  const [editingItemId, setEditingItemId] = useState<string | null>(null)
  const [draftValues, setDraftValues] = useState<Record<string, DraftValue>>({})
  const [initialDraftValues, setInitialDraftValues] = useState<Record<string, DraftValue>>({})
  const [savingEdit, setSavingEdit] = useState(false)
  const [installmentPolicyTogglePending, setInstallmentPolicyTogglePending] = useState<{
    itemId: string
    key: string
  } | null>(null)

  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const invoiceLines = useMemo(
    () => items.map((item) => ({ item, line: buildInvoiceLineMeta(item) })),
    [items]
  )
  const isPendingGroup = proposalGroup.status === 'pending'
  const isInstallmentGroup =
    proposalGroup.kind === 'create_installment' || proposalGroup.kind === 'settle_installment'
  const isBudgetPlanGroup = proposalGroup.kind === 'budget_plan'
  const isSubscriptionGroup =
    proposalGroup.kind === 'subscription_change' || proposalGroup.kind === 'create_subscription'
  const activeBudgetItem = useMemo(() => {
    if (!isBudgetPlanGroup || items.length === 0) {
      return null
    }
    return items.find((item) => item.item_id === activeBudgetItemId) ?? items[0]
  }, [activeBudgetItemId, isBudgetPlanGroup, items])
  const hasPendingItems = items.some((item) => item.status === 'pending')
  const canEdit = canAct && isPendingGroup && !!onEditProposalGroupItem
  const groupApproveLabel = items.length > 1 ? 'Approve all' : 'Approve'
  const groupRejectLabel = items.length > 1 ? 'Reject all' : 'Reject'
  const factLookup = useMemo(() => new Map(facts.map((fact) => [fact.id, fact])), [facts])
  const claimLookup = useMemo(
    () => new Map(verifiedClaims.map((claim) => [claim.fact_id, claim])),
    [verifiedClaims]
  )
  const inlineFactCtx = useMemo(
    (): InlineFactRenderCtx => ({
      factLookup,
      claimLookup,
      selectedFactId,
      onFactSelect,
    }),
    [claimLookup, factLookup, onFactSelect, selectedFactId]
  )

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

    setPendingAction(approved ? 'approve' : 'reject')
    try {
      await handler(messageId, proposalGroup.group_id, proposalGroup.version)
    } finally {
      setPendingAction(null)
    }
  }

  const handleBudgetPlanApprove = async (item: ProposalItemView) => {
    if (
      !canAct ||
      pendingAction !== null ||
      pendingBudgetItemId !== null ||
      savingEdit ||
      !onApproveProposalGroupItem
    ) {
      return
    }
    const scope = budgetPlanScopes[item.item_id]
    if (scope !== 'this_month' && scope !== 'from_month') {
      return
    }
    setPendingBudgetItemId(item.item_id)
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
    }
  }

  const invoiceDate =
    typeof proposalGroup.created_at === 'string' && proposalGroup.created_at.trim().length > 0
      ? new Date(proposalGroup.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })
      : null
  const invoiceTotals = useMemo(() => {
    if (invoiceLines.length === 0) {
      return null
    }
    let sum = 0
    let income = 0
    let expense = 0
    let currency: string | null = null
    let supportsDirectionalSummary = true
    for (const { line } of invoiceLines) {
      if (line.amountNumeric === null || line.currency === null) {
        return null
      }
      if (currency === null) {
        currency = line.currency
      } else if (currency !== line.currency) {
        return null
      }
      sum += line.amountNumeric
      if (line.transactionType === 'income') {
        income += line.amountNumeric
      } else if (line.transactionType === 'expense') {
        expense += line.amountNumeric
      } else {
        supportsDirectionalSummary = false
      }
    }
    return {
      sum,
      income,
      expense,
      net: income - expense,
      currency,
      showDirectionalSummary: supportsDirectionalSummary && income > 0 && expense > 0,
    }
  }, [invoiceLines])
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
    ledgerEditActive ||
    installmentLedgerEditActive ||
    subscriptionLedgerEditActive ||
    isInstallmentGroup
  const categoryLookupActive = ledgerLookupActive || isBudgetPlanGroup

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

  const { data: accountsData } = useAccountsForType(draftTxnType, { enabled: ledgerLookupActive })
  const { data: categoriesRes } = useListCategoriesCategoriesGet({
    query: { enabled: categoryLookupActive },
  })
  const { data: businessTagsData } = useTransactionBusinessTags()

  const categories = useMemo((): CategoryOption[] => {
    if (
      categoriesRes &&
      'items' in categoriesRes &&
      Array.isArray((categoriesRes as { items: unknown }).items)
    ) {
      return (categoriesRes as { items: CategoryOption[] }).items
    }
    return []
  }, [categoriesRes])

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

  useEffect(() => {
    if (!isBudgetPlanGroup || items.length === 0) {
      return
    }
    if (!activeBudgetItemId || !items.some((item) => item.item_id === activeBudgetItemId)) {
      setActiveBudgetItemId(items[0].item_id)
    }
  }, [activeBudgetItemId, isBudgetPlanGroup, items])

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
    onEditProposalGroupItem,
    pendingAction,
    pendingBudgetItemId,
    budgetPlanScopes,
    setBudgetPlanScopes,
    activeBudgetItemId,
    setActiveBudgetItemId,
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
    isSubscriptionGroup,
    activeBudgetItem,
    hasPendingItems,
    canEdit,
    groupApproveLabel,
    groupRejectLabel,
    inlineFactCtx,
    startEdit,
    cancelEdit,
    toggleInstallmentPolicyField,
    saveEdit,
    handleGroupDecision,
    handleBudgetPlanApprove,
    invoiceDate,
    invoiceTotals,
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
  const {
    proposalGroup,
    canAct,
    onApproveProposalGroup,
    onApproveProposalGroupItem,
    onRejectProposalGroup,
    onEditProposalGroupItem,
    pendingAction,
    pendingBudgetItemId,
    budgetPlanScopes,
    setBudgetPlanScopes,
    setActiveBudgetItemId,
    editingItemId,
    draftValues,
    setDraftValues,
    savingEdit,
    installmentPolicyTogglePending,
    items,
    isPendingGroup,
    isInstallmentGroup,
    isBudgetPlanGroup,
    isSubscriptionGroup,
    activeBudgetItem,
    hasPendingItems,
    canEdit,
    groupApproveLabel,
    groupRejectLabel,
    inlineFactCtx,
    startEdit,
    cancelEdit,
    toggleInstallmentPolicyField,
    saveEdit,
    handleGroupDecision,
    handleBudgetPlanApprove,
    invoiceDate,
    invoiceTotals,
    visibleInvoiceLines,
    invoiceSectionSubtotals,
    categoryLabelById,
    hasMissingRequiredTags,
    showProposalFooter,
    editingItemMissingRequiredTag,
    proposalLedgerDraftCtx,
  } = controller

  return (
    <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
      {!isSubscriptionGroup ? (
        <CardHeader className="flex flex-col gap-0 p-0">
          <div className="flex items-start justify-between gap-4 px-6 pb-5 pt-6">
            <div className="flex min-w-0 flex-col gap-1">
              <CardTitle className="text-balance text-lg font-semibold leading-snug tracking-tight text-foreground">
                Proposal
              </CardTitle>
            </div>
            <Badge
              variant={proposalStatusBadgeVariant(proposalGroup.status)}
              size="sm"
              className="shrink-0"
            >
              {proposalStatusLabel(proposalGroup.status)}
            </Badge>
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
                  {renderInlineFactRefs(proposalGroup.summary, inlineFactCtx, 'proposal-summary')}
                </p>
              </>
            ) : isBudgetPlanGroup ? null : (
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
        <div className={cn('overflow-x-auto px-6 pb-5', isSubscriptionGroup && 'pb-30 pt-5')}>
          {isBudgetPlanGroup ? (
            <div className="flex flex-col gap-4">
              {items.length > 1 ? (
                <div
                  className="flex flex-wrap items-center gap-1.5"
                  role="tablist"
                  aria-label="Budget plan scenarios"
                >
                  {items.map((item) => {
                    const active = item.item_id === activeBudgetItem?.item_id
                    return (
                      <button
                        key={item.item_id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={cn(
                          'h-7 rounded-md border px-2.5 text-[11px] transition-colors',
                          active
                            ? 'border-foreground bg-foreground text-background'
                            : 'border-border bg-background text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                        )}
                        onClick={() => setActiveBudgetItemId(item.item_id)}
                      >
                        {budgetPlanScenarioTitle(item)}
                      </button>
                    )
                  })}
                </div>
              ) : null}
              <div className="relative pb-6">
                {items.length > 1 ? (
                  <>
                    <div className="absolute inset-x-4 bottom-3 top-3 rounded-lg border border-border/25 bg-muted/30" />
                    <div className="absolute inset-x-8 bottom-0 top-6 rounded-lg border border-border/20 bg-muted/15" />
                  </>
                ) : null}
                <div className="relative z-10 rounded-lg border border-border/55 bg-card px-4 shadow-[0_1px_2px_rgba(0,0,0,0.025)]">
                  {activeBudgetItem
                    ? renderBudgetPlanScenarioCard(
                        activeBudgetItem,
                        budgetPlanScopes[activeBudgetItem.item_id] ?? '',
                        (scope) =>
                          setBudgetPlanScopes((current) => ({
                            ...current,
                            [activeBudgetItem.item_id]: scope,
                          })),
                        handleBudgetPlanApprove,
                        pendingBudgetItemId,
                        canAct && isPendingGroup && Boolean(onApproveProposalGroupItem),
                        categoryLabelById,
                        inlineFactCtx
                      )
                    : null}
                </div>
              </div>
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
              invoiceDate={invoiceDate}
              visibleInvoiceLines={visibleInvoiceLines}
              invoiceTotals={invoiceTotals}
              invoiceSectionSubtotals={invoiceSectionSubtotals}
              editingItemId={editingItemId}
              canEdit={canEdit}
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

      {isPendingGroup && hasPendingItems ? (
        <div className="flex flex-wrap items-center justify-end gap-1.5 bg-background px-6 pb-[22px] pt-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
            disabled={!canAct || pendingAction !== null || savingEdit || !onRejectProposalGroup}
            aria-disabled={installmentPolicyTogglePending !== null}
            aria-busy={pendingAction === 'reject'}
            onClick={() => {
              void handleGroupDecision(false)
            }}
          >
            {pendingAction === 'reject' ? 'Rejecting…' : groupRejectLabel}
          </Button>
          {!isBudgetPlanGroup ? (
            <Button
              type="button"
              size="sm"
              className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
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
            </Button>
          ) : null}
        </div>
      ) : !isPendingGroup && isSubscriptionGroup ? (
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
}
