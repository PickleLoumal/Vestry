import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  InstallmentConfirmationSheet,
  InstallmentCreateForm,
  InstallmentDetailDialog,
  InstallmentEditDialog,
  type InstallmentPreviewData,
  type InstallmentPreviewInput,
  InstallmentStatRail,
  InstallmentsTable,
  daysUntil,
  useCreateInstallment,
  useInstallments,
  usePreviewInstallment,
  useUpdateInstallment,
} from '@/components/installments'
import { InstallmentDeleteDialog } from '@/components/installments/InstallmentDeleteDialog'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { Button, workspaceAddButtonClassName } from '@/components/ui/Button'
import { OVERVIEW_KPI_GRID_CLASS_NAME, OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import { OverviewSectionTitle } from '@/components/ui/OverviewSectionTitle'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { Skeleton } from '@/components/ui/skeleton'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { useListCategoriesCategoriesGet } from '@/shared/api/generated/endpoints/categories/categories'
import type {
  CategoryResponse,
  InstallmentResponse,
  InstallmentUpdateRequest,
} from '@/shared/api/generated/model'
import { Alert02Icon, CreditCardIcon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router'

type FilterMode = 'all' | 'active' | 'due-soon' | 'completed'

const FILTERS: Array<{ value: FilterMode; label: string }> = [
  { value: 'active', label: 'Active' },
  { value: 'due-soon', label: 'Due ≤ 7d' },
  { value: 'completed', label: 'Completed' },
  { value: 'all', label: 'All' },
]

function extractArray<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[]
  if (!payload || typeof payload !== 'object') return []

  const record = payload as Record<string, unknown>
  if (Array.isArray(record.items)) return record.items as T[]
  if (Array.isArray(record.data)) return record.data as T[]

  return []
}

function filterInstallments(
  plans: InstallmentResponse[],
  filter: FilterMode,
  todayDate: Date
): InstallmentResponse[] {
  const today = todayDate.getTime()

  const filtered = plans.filter((plan) => {
    const status = plan.status ?? 'active'
    if (filter === 'active') return status === 'active'
    if (filter === 'completed') return status === 'completed'
    if (filter === 'due-soon') {
      if (status !== 'active' || !plan.next_due_date) return false
      const days = Math.round(
        (new Date(`${plan.next_due_date}T00:00:00`).setHours(0, 0, 0, 0) - today) / 86_400_000
      )
      return days <= 7
    }
    return true
  })

  const sortByDue = (a: InstallmentResponse, b: InstallmentResponse) => {
    return daysUntil(a.next_due_date, todayDate) - daysUntil(b.next_due_date, todayDate)
  }

  return filtered.sort(sortByDue)
}

export function InstallmentsPage() {
  const timezone = useProfileTimezone()
  const today = useMemo(
    () => dateFromLocalDateKey(getLocalDateKey(new Date(), timezone)),
    [timezone]
  )
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [isSheetOpen, setIsSheetOpen] = useState(false)
  const [filter, setFilter] = useState<FilterMode>('active')
  const [draftRequest, setDraftRequest] = useState<InstallmentPreviewInput | null>(null)
  const [previewData, setPreviewData] = useState<InstallmentPreviewData | null>(null)
  const [createIdempotencyKey, setCreateIdempotencyKey] = useState<string | null>(null)
  const [editingInstallment, setEditingInstallment] = useState<InstallmentResponse | null>(null)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [deletingInstallment, setDeletingInstallment] = useState<InstallmentResponse | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const { data, isLoading, isError } = useInstallments(false)
  const {
    data: accountsRes,
    isLoading: accountsLoading,
    isError: accountsError,
  } = useListAccountsAccountsGet()
  const { data: categoriesRes } = useListCategoriesCategoriesGet()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const pageLoading = isLoading || reportingCurrencyLoading || !reportingCurrency
  const layoutContext = useOutletContext<AppLayoutChatOutletContext | null>()
  const previewInstallment = usePreviewInstallment()
  const createInstallment = useCreateInstallment()
  const updateInstallment = useUpdateInstallment()

  const accounts = accountsRes?.data ?? []
  const categories = useMemo(() => extractArray<CategoryResponse>(categoriesRes), [categoriesRes])
  const fxRates = layoutContext?.marketData?.fx_rates

  const accountsById = useMemo(
    () => new Map(accounts.map((account) => [account.id, account])),
    [accounts]
  )
  const accountNameById = useMemo(() => {
    const map = new Map<string, string>()
    for (const account of accounts) {
      map.set(account.id, account.name)
    }
    return map
  }, [accounts])
  const categoriesById = useMemo(
    () => new Map(categories.map((category) => [category.id, category])),
    [categories]
  )

  const installments = useMemo(() => {
    const items = data?.items ?? []
    return [...items].sort((left, right) => {
      const leftTime = Date.parse(left.next_due_date ?? left.start_date)
      const rightTime = Date.parse(right.next_due_date ?? right.start_date)
      return leftTime - rightTime
    })
  }, [data])

  const visibleInstallments = useMemo(
    () => filterInstallments(installments, filter, today),
    [installments, filter, today]
  )
  const filterCounts = useMemo(
    () =>
      Object.fromEntries(
        FILTERS.map((option) => [
          option.value,
          filterInstallments(installments, option.value, today).length,
        ])
      ) as Record<FilterMode, number>,
    [installments, today]
  )

  const isEmpty = installments.length === 0
  const detailInstallment = installments.find((plan) => plan.id === detailId) ?? null

  const openCreate = () => {
    setActionError(null)
    setDraftRequest(null)
    setPreviewData(null)
    setCreateIdempotencyKey(null)
    setIsSheetOpen(false)
    setIsFormOpen(true)
  }

  const closeFlow = () => {
    setIsFormOpen(false)
    setIsSheetOpen(false)
    setDraftRequest(null)
    setPreviewData(null)
    setCreateIdempotencyKey(null)
  }

  const handlePreview = async (request: InstallmentPreviewInput) => {
    try {
      setActionError(null)
      const preview = await previewInstallment.mutateAsync(request)
      setDraftRequest({
        ...request,
        adjustment_date: preview.summary.adjustment_date,
      })
      setPreviewData(preview)
      setCreateIdempotencyKey(`ui:installment:${crypto.randomUUID()}`)
      setIsFormOpen(false)
      setIsSheetOpen(true)
    } catch {
      setActionError('Failed to generate the confirmation sheet. Please review the form and retry.')
    }
  }

  const handleConfirm = async () => {
    if (!draftRequest || !createIdempotencyKey) return
    try {
      setActionError(null)
      await createInstallment.mutateAsync({
        ...draftRequest,
        idempotency_key: createIdempotencyKey,
      })
      closeFlow()
    } catch {
      setActionError('Failed to create the installment. Retrying is safe.')
    }
  }

  const handleUpdateInstallment = async (data: InstallmentUpdateRequest) => {
    if (!editingInstallment) return
    try {
      setActionError(null)
      await updateInstallment.mutateAsync({
        installmentId: editingInstallment.id,
        data,
      })
      setEditingInstallment(null)
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : 'Failed to update installment. Please try again.'
      )
    }
  }

  const previewAccountLabel = draftRequest
    ? accountsById.get(draftRequest.account_id)?.name
    : undefined
  const previewCategoryLabel = draftRequest?.category_id
    ? categoriesById.get(draftRequest.category_id)?.name
    : undefined

  const headerActions = (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className={workspaceAddButtonClassName}
      onClick={openCreate}
    >
      <HugeiconsIcon
        icon={PlusSignIcon}
        size={14}
        strokeWidth={1.8}
        className="shrink-0 text-muted-foreground"
        aria-hidden
      />
      Create installment
    </Button>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Installments' }]} actions={headerActions} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container mx-auto flex min-h-full w-full max-w-[1600px] flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Installments"
        >
          {/* ───────────── Banners ───────────── */}
          {(actionError || isError) && (
            <VestryStatusPill
              role="alert"
              tone="warning"
              className="h-auto min-h-6 w-fit max-w-full self-start"
              icon={
                <HugeiconsIcon
                  icon={Alert02Icon}
                  size={14}
                  strokeWidth={1.7}
                  className="shrink-0"
                  aria-hidden
                />
              }
            >
              {actionError ?? 'Failed to load installments. Please refresh and retry.'}
            </VestryStatusPill>
          )}

          {!pageLoading && !isError && isEmpty ? (
            <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
              <HugeiconsIcon
                icon={CreditCardIcon}
                size={20}
                strokeWidth={1.6}
                className="text-muted-foreground"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">No installments yet</p>
                <p className="text-[13px] tracking-[-0.01em] text-subtle">
                  Track a purchase or convert a card statement into scheduled payments.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={openCreate}
                className={workspaceAddButtonClassName}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-muted-foreground"
                  aria-hidden
                />
                Create installment
              </Button>
            </output>
          ) : (
            <>
              {/* ───────────── KPI rail ───────────── */}
              {pageLoading ? (
                <div className={OVERVIEW_KPI_GRID_CLASS_NAME}>
                  {[0, 1, 2, 3].map((index) => (
                    <OverviewKpiCard
                      key={index}
                      label={<Skeleton className="h-3 w-24 rounded-md bg-surface-pressed/80" />}
                    >
                      <Skeleton className="h-9 w-32 rounded-lg" />
                      <Skeleton className="h-3 w-40 rounded" />
                    </OverviewKpiCard>
                  ))}
                </div>
              ) : (
                <InstallmentStatRail
                  installments={installments}
                  baseCurrency={reportingCurrency}
                  fxRates={fxRates}
                />
              )}

              {/* ───────────── Standing plans (Cards list) ───────────── */}
              <section className="flex min-h-0 flex-1 flex-col">
                <OverviewSectionTitle>Installments</OverviewSectionTitle>
                <fieldset
                  className="m-0 mb-3 flex flex-wrap gap-2 border-0 px-2 py-0"
                  aria-label="Filter installments"
                >
                  {FILTERS.map((option) => {
                    const selected = filter === option.value
                    const count = filterCounts[option.value]
                    return (
                      <VestryFilterPill
                        key={option.value}
                        label={option.label}
                        count={count}
                        selected={selected}
                        onClick={() => setFilter(option.value)}
                      />
                    )
                  })}
                </fieldset>

                {pageLoading ? (
                  <VestryCard padding="md" className={OVERVIEW_OUTER_CARD_SHADOW_CLASS}>
                    {[1, 2, 3, 4].map((index) => (
                      <Skeleton key={index} className="my-4 h-6 w-full" />
                    ))}
                  </VestryCard>
                ) : visibleInstallments.length === 0 ? (
                  <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
                    <EmptyFilterIllustration />
                    <p className="text-[13px] tracking-[-0.01em] text-muted-foreground">
                      No installments matching this filter
                    </p>
                  </output>
                ) : (
                  <InstallmentsTable
                    installments={visibleInstallments}
                    accountNameById={accountNameById}
                    accounts={accounts}
                    onOpenDetails={(plan) => {
                      setActionError(null)
                      setDetailId(plan.id)
                    }}
                  />
                )}
              </section>
            </>
          )}
        </main>
      </div>

      <InstallmentCreateForm
        open={isFormOpen}
        accounts={accounts}
        accountsLoading={accountsLoading}
        accountsError={accountsError}
        categories={categories}
        initialValue={draftRequest}
        isPreviewPending={previewInstallment.isPending}
        submitError={isFormOpen ? actionError : null}
        onClose={() => setIsFormOpen(false)}
        onPreview={handlePreview}
      />

      <InstallmentConfirmationSheet
        open={isSheetOpen}
        preview={previewData}
        draft={draftRequest}
        accountLabel={previewAccountLabel}
        categoryLabel={previewCategoryLabel}
        submitError={isSheetOpen ? actionError : null}
        isSubmitting={createInstallment.isPending}
        onBack={() => {
          setIsSheetOpen(false)
          setIsFormOpen(true)
        }}
        onConfirm={handleConfirm}
        onOpenChange={(open) => {
          if (!open) {
            closeFlow()
          } else {
            setIsSheetOpen(true)
          }
        }}
      />

      <InstallmentDetailDialog
        installment={detailInstallment}
        accountNetwork={
          detailInstallment
            ? accountsById.get(detailInstallment.account_id)?.card_network
            : undefined
        }
        cardLast4={
          detailInstallment ? accountsById.get(detailInstallment.account_id)?.card_last4 : undefined
        }
        accountName={
          detailInstallment ? accountNameById.get(detailInstallment.account_id) : undefined
        }
        categoryName={
          detailInstallment?.category_id
            ? categoriesById.get(detailInstallment.category_id)?.name
            : undefined
        }
        open={
          detailInstallment !== null && editingInstallment === null && deletingInstallment === null
        }
        editing={editingInstallment !== null || deletingInstallment !== null}
        onOpenChange={(open) => {
          if (!open) setDetailId(null)
        }}
        onEdit={(plan) => {
          setActionError(null)
          setEditingInstallment(plan)
        }}
        onDelete={setDeletingInstallment}
      />

      {deletingInstallment && (
        <InstallmentDeleteDialog
          key={deletingInstallment.id}
          installment={deletingInstallment}
          onClose={() => setDeletingInstallment(null)}
          onDeleted={() => {
            setDeletingInstallment(null)
            setDetailId(null)
          }}
        />
      )}

      <InstallmentEditDialog
        accounts={accounts}
        categories={categories}
        open={editingInstallment !== null}
        installment={editingInstallment}
        isSubmitting={updateInstallment.isPending}
        submitError={editingInstallment ? actionError : null}
        onOpenChange={(open) => {
          if (!open) {
            setEditingInstallment(null)
          }
        }}
        onSubmit={handleUpdateInstallment}
      />
    </div>
  )
}
