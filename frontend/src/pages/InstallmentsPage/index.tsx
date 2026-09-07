import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { MoneyParts } from '@/components/common/MoneyParts'
import {
  FREQUENCY_LABEL,
  FREQUENCY_ORDER,
  InstallmentCards,
  InstallmentConfirmationSheet,
  InstallmentCreateForm,
  InstallmentDetailDialog,
  InstallmentEditDialog,
  type InstallmentPreviewData,
  type InstallmentPreviewInput,
  InstallmentStatRail,
  daysUntil,
  getFrequency,
  useCreateInstallment,
  useInstallments,
  usePreviewInstallment,
  useUpdateInstallment,
} from '@/components/installments'
import type { AppLayoutChatOutletContext } from '@/components/layout/appLayoutChatOutletContext'
import { summarizeConvertedMoney } from '@/components/subscriptions'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { OVERVIEW_KPI_GRID_CLASS_NAME, OverviewKpiCard } from '@/components/ui/OverviewKpiCard'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'
import { Separator } from '@/components/ui/separator'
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
import { CreditCardIcon, PlusSignIcon } from '@hugeicons/core-free-icons'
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

interface InstallmentGroup {
  frequency: (typeof FREQUENCY_ORDER)[number] | 'inactive'
  label: string
  items: InstallmentResponse[]
  isClosed: boolean
}

function groupInstallments(
  plans: InstallmentResponse[],
  filter: FilterMode,
  todayDate: Date
): InstallmentGroup[] {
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

  const buckets = new Map<string, InstallmentResponse[]>()
  const closed: InstallmentResponse[] = []

  for (const plan of filtered) {
    const status = plan.status ?? 'active'
    if (status !== 'active') {
      closed.push(plan)
      continue
    }
    const key = getFrequency(plan)
    if (!buckets.has(key)) buckets.set(key, [])
    buckets.get(key)?.push(plan)
  }

  const groups: InstallmentGroup[] = []

  for (const freq of FREQUENCY_ORDER) {
    const items = buckets.get(freq) ?? []
    if (items.length === 0) continue
    const sorted = [...items].sort(sortByDue)
    groups.push({
      frequency: freq,
      label: FREQUENCY_LABEL[freq] ?? freq,
      items: sorted,
      isClosed: false,
    })
  }

  if (closed.length > 0 && filter !== 'active' && filter !== 'due-soon') {
    groups.push({
      frequency: 'inactive',
      label: closed.every((plan) => plan.status === 'completed')
        ? 'Completed'
        : closed.every((plan) => plan.status === 'cancelled')
          ? 'Cancelled'
          : 'Completed and cancelled',
      items: [...closed].sort(sortByDue),
      isClosed: true,
    })
  }

  return groups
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

  const groups = useMemo(
    () => groupInstallments(installments, filter, today),
    [installments, filter, today]
  )
  const filterCounts = useMemo(
    () =>
      Object.fromEntries(
        FILTERS.map((option) => [
          option.value,
          groupInstallments(installments, option.value, today).reduce(
            (total, group) => total + group.items.length,
            0
          ),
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
      setDraftRequest(request)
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
      onClick={openCreate}
      className="h-7 gap-1.5 rounded-[8px] border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
    >
      <HugeiconsIcon
        icon={PlusSignIcon}
        size={14}
        strokeWidth={1.8}
        className="shrink-0 text-zinc-500"
        aria-hidden
      />
      Create installment
    </Button>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Installments' }]} actions={headerActions} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Installments"
        >
          {/* ───────────── Banners ───────────── */}
          {(actionError || isError) && (
            <Alert variant="destructive" className="border-rose-200 bg-rose-50 text-rose-700">
              <AlertTitle>Request failed</AlertTitle>
              <AlertDescription>
                {actionError ?? 'Failed to load installments. Please refresh and retry.'}
              </AlertDescription>
            </Alert>
          )}

          {!pageLoading && !isError && isEmpty ? (
            <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
              <HugeiconsIcon
                icon={CreditCardIcon}
                size={20}
                strokeWidth={1.6}
                className="text-zinc-500"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-zinc-500">No installments yet</p>
                <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                  Track a purchase or convert a card statement into scheduled payments.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={openCreate}
                className="h-7 gap-1.5 rounded-[8px] border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 shadow-none hover:bg-zinc-50 hover:text-zinc-700"
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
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
                      label={<Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />}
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

              <Separator className="bg-zinc-200/70" decorative />

              {/* ───────────── Standing plans (Cards list) ───────────── */}
              <div className="flex min-h-0 flex-1 flex-col gap-6">
                <fieldset
                  className="m-0 flex flex-wrap gap-2 border-0 p-0"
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
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
                    {[1, 2, 3, 4, 5, 6].map((index) => (
                      <Card key={index} className="flex flex-col gap-4 p-6 shadow-none">
                        <Skeleton className="h-5 w-32 rounded-md bg-zinc-100" />
                        <div className="flex items-center gap-3">
                          <Skeleton className="h-12 w-12 rounded-md bg-zinc-100" />
                          <div className="flex flex-col gap-2">
                            <Skeleton className="h-4 w-24 bg-zinc-100" />
                            <Skeleton className="h-3 w-16 bg-zinc-100" />
                          </div>
                        </div>
                      </Card>
                    ))}
                  </div>
                ) : groups.length === 0 ? (
                  <output className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center">
                    <EmptyFilterIllustration />
                    <p className="text-[13px] tracking-[-0.01em] text-zinc-500">
                      No installments matching this filter
                    </p>
                  </output>
                ) : (
                  <div className="flex flex-col gap-10">
                    {groups.map((group) => {
                      const groupSubtotal = summarizeConvertedMoney(
                        group.items,
                        reportingCurrency,
                        fxRates,
                        (plan) => plan.regular_payment_amount,
                        (plan) => plan.currency
                      )

                      return (
                        <section key={group.frequency} aria-label={`${group.label} installments`}>
                          <header className="mb-4 flex items-baseline justify-between gap-4 border-b border-zinc-200/70 pb-2">
                            <div className="flex items-baseline gap-3">
                              <h2 className="text-sm font-medium text-zinc-900">{group.label}</h2>
                              <span className="text-xs text-muted-foreground/70">
                                {group.items.length} {group.items.length === 1 ? 'plan' : 'plans'}
                              </span>
                            </div>
                            {!group.isClosed && groupSubtotal.convertedCount > 0 && (
                              <p className="text-xs text-muted-foreground">
                                <MoneyParts
                                  amount={groupSubtotal.amount}
                                  currency={groupSubtotal.targetCurrency}
                                  options={{ minimumFractionDigits: 0, maximumFractionDigits: 2 }}
                                />
                                {groupSubtotal.convertedCount < groupSubtotal.totalCount
                                  ? '+'
                                  : null}
                              </p>
                            )}
                          </header>

                          <InstallmentCards
                            installments={group.items}
                            accountNameById={accountNameById}
                            onOpenDetails={(installment) => {
                              setActionError(null)
                              setDetailId(installment.id)
                            }}
                          />
                        </section>
                      )
                    })}
                  </div>
                )}
              </div>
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
        open={detailInstallment !== null && editingInstallment === null}
        editing={editingInstallment !== null}
        onOpenChange={(open) => {
          if (!open) setDetailId(null)
        }}
        onEdit={(plan) => {
          setActionError(null)
          setEditingInstallment(plan)
        }}
      />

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
