import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  FREQUENCY_LABEL,
  FREQUENCY_ORDER,
  InstallmentCards,
  InstallmentConfirmationSheet,
  InstallmentEditDialog,
  InstallmentInsights,
  InstallmentSettleForm,
  type InstallmentSettlePreviewData,
  type InstallmentSettleRequestInput,
  InstallmentStatRail,
  classifyDue,
  daysUntil,
  formatMoney,
  getFrequency,
  normalizeMonthlyAmount,
  useInstallments,
  usePreviewInstallmentSettle,
  useRunInstallmentAutoPost,
  useSettleInstallment,
  useUpdateInstallment,
} from '@/components/installments'
import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { useListCategoriesCategoriesGet } from '@/shared/api/generated/endpoints/categories/categories'
import { useListLedgersLedgersGet } from '@/shared/api/generated/endpoints/ledgers/ledgers'
import type {
  AccountResponse,
  CategoryResponse,
  InstallmentResponse,
  InstallmentUpdateRequest,
  LedgerResponse,
} from '@/shared/api/generated/model'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Loader2, Plus, Zap } from 'lucide-react'
import { useMemo, useState, useTransition } from 'react'

type FilterMode = 'all' | 'active' | 'due-soon' | 'closed'

const FILTERS: Array<{ value: FilterMode; label: string }> = [
  { value: 'active', label: 'Active' },
  { value: 'due-soon', label: 'Due ≤ 7d' },
  { value: 'closed', label: 'Closed' },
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

function getLedgerCreatedAtMs(createdAt: string | Date | null | undefined): number {
  if (!createdAt) return Number.MAX_SAFE_INTEGER
  const value = new Date(createdAt).getTime()
  return Number.isFinite(value) ? value : Number.MAX_SAFE_INTEGER
}

function getCanonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return getLedgerCreatedAtMs(ledger.created_at) < getLedgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

interface InstallmentGroup {
  frequency: (typeof FREQUENCY_ORDER)[number] | 'closed'
  label: string
  items: InstallmentResponse[]
  monthlySubtotal: number
  isClosed: boolean
}

function groupInstallments(plans: InstallmentResponse[], filter: FilterMode): InstallmentGroup[] {
  const today = new Date().setHours(0, 0, 0, 0)

  const filtered = plans.filter((plan) => {
    const status = plan.status ?? 'active'
    if (filter === 'active') return status === 'active'
    if (filter === 'closed') return status !== 'active'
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
    return daysUntil(a.next_due_date) - daysUntil(b.next_due_date)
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
    const monthlySubtotal = sorted.reduce((sum, p) => sum + normalizeMonthlyAmount(p), 0)
    groups.push({
      frequency: freq,
      label: FREQUENCY_LABEL[freq] ?? freq,
      items: sorted,
      monthlySubtotal,
      isClosed: false,
    })
  }

  if (closed.length > 0 && filter !== 'active' && filter !== 'due-soon') {
    groups.push({
      frequency: 'closed',
      label: 'Closed',
      items: [...closed].sort(sortByDue),
      monthlySubtotal: 0,
      isClosed: true,
    })
  }

  return groups
}

export function InstallmentsPage() {
  const reduceMotion = useReducedMotion()
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [isSheetOpen, setIsSheetOpen] = useState(false)
  const [filter, setFilter] = useState<FilterMode>('active')
  const [draftRequest, setDraftRequest] = useState<InstallmentSettleRequestInput | null>(null)
  const [previewData, setPreviewData] = useState<InstallmentSettlePreviewData | null>(null)
  const [editingInstallment, setEditingInstallment] = useState<InstallmentResponse | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)
  const [, startTransition] = useTransition()

  const { data, isLoading, isError } = useInstallments(false)
  const { data: accountsRes } = useListAccountsAccountsGet()
  const { data: categoriesRes } = useListCategoriesCategoriesGet()
  const { data: ledgersRes } = useListLedgersLedgersGet()
  const previewInstallment = usePreviewInstallmentSettle()
  const settleInstallment = useSettleInstallment()
  const updateInstallment = useUpdateInstallment()
  const runAutoPost = useRunInstallmentAutoPost()

  const accounts = useMemo(() => extractArray<AccountResponse>(accountsRes), [accountsRes])
  const categories = useMemo(() => extractArray<CategoryResponse>(categoriesRes), [categoriesRes])
  const ledgers = useMemo(() => extractArray<LedgerResponse>(ledgersRes), [ledgersRes])
  const reportingCurrency = getCanonicalLedger(ledgers)?.reporting_currency ?? 'HKD'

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

  const groups = useMemo(() => groupInstallments(installments, filter), [installments, filter])
  const totalShown = groups.reduce((sum, g) => sum + g.items.length, 0)

  const overdueCount = useMemo(() => {
    return installments.filter((p) => {
      if ((p.status ?? 'active') !== 'active') return false
      if (!p.next_due_date) return false
      return classifyDue(daysUntil(p.next_due_date)) === 'overdue'
    }).length
  }, [installments])

  const isEmpty = installments.length === 0

  const openCreate = () => {
    setActionError(null)
    setSuccessMessage(null)
    setDraftRequest(null)
    setPreviewData(null)
    setIsSheetOpen(false)
    setIsFormOpen(true)
  }

  const closeFlow = () => {
    setIsFormOpen(false)
    setIsSheetOpen(false)
    setDraftRequest(null)
    setPreviewData(null)
  }

  const handlePreview = async (request: InstallmentSettleRequestInput) => {
    try {
      setActionError(null)
      setSuccessMessage(null)
      const preview = await previewInstallment.mutateAsync(request)
      setDraftRequest(request)
      setPreviewData(preview)
      setIsFormOpen(false)
      setIsSheetOpen(true)
    } catch {
      setActionError('Failed to generate the confirmation sheet. Please review the form and retry.')
    }
  }

  const handleConfirm = async () => {
    if (!draftRequest) return
    try {
      setActionError(null)
      const result = await settleInstallment.mutateAsync(draftRequest)
      closeFlow()
      setSuccessMessage(
        result.record_first_payment
          ? `Installment settled for ${result.installment.name}. Adjustment and first payment were recorded, while future charges stay excluded from analytics.`
          : `Installment settled for ${result.installment.name}. Adjustment was created now, and the first charge stays pending until due.`
      )
    } catch {
      setActionError('Failed to confirm settlement. Please try again.')
    }
  }

  const handleAutoPost = async () => {
    try {
      setActionError(null)
      const result = await runAutoPost.mutateAsync()
      setSuccessMessage(
        result.posted_count > 0
          ? `${result.posted_count} installment ${result.posted_count === 1 ? 'period' : 'periods'} posted automatically.`
          : 'No installment periods were due for auto-post.'
      )
    } catch {
      setActionError('Auto-post failed. Please try again.')
    }
  }

  const handleUpdateInstallment = async (data: InstallmentUpdateRequest) => {
    if (!editingInstallment) return
    try {
      setActionError(null)
      const updated = await updateInstallment.mutateAsync({
        installmentId: editingInstallment.id,
        data,
      })
      setEditingInstallment(null)
      setSuccessMessage(`Installment updated for ${updated.name}.`)
    } catch {
      setActionError('Failed to update installment. Please try again.')
    }
  }

  const previewAccountLabel = draftRequest
    ? accountsById.get(draftRequest.account_id)?.name
    : undefined
  const previewCategoryLabel = draftRequest?.category_id
    ? categoriesById.get(draftRequest.category_id)?.name
    : undefined

  const headerActions = (
    <>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={handleAutoPost}
        disabled={runAutoPost.isPending}
        aria-busy={runAutoPost.isPending}
        className="h-8 px-2.5 text-[13px] font-medium text-muted-foreground shadow-none hover:text-foreground"
      >
        {runAutoPost.isPending ? (
          <>
            <Loader2 data-icon="inline-start" className="animate-spin" />
            Posting…
          </>
        ) : (
          <>
            <Zap data-icon="inline-start" className="size-3.5" />
            Run auto-post
          </>
        )}
      </Button>
      <Button
        type="button"
        size="sm"
        onClick={openCreate}
        className="h-8 px-2.5 text-[13px] font-medium shadow-none"
      >
        <Plus data-icon="inline-start" className="size-3.5" />
        Settle installment
      </Button>
    </>
  )

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Installments' }]}
        actions={headerActions}
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="flex w-full flex-col gap-8 p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text"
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

          {!actionError && !isError && successMessage && (
            <Alert className="border-emerald-200 bg-emerald-50/70 text-emerald-900">
              <AlertTitle className="text-sm">Updated</AlertTitle>
              <AlertDescription className="text-xs text-emerald-800/80">
                {successMessage}
              </AlertDescription>
            </Alert>
          )}

          {!isError && overdueCount > 0 && (
            <Alert className="border-amber-200 bg-amber-50/60 text-amber-900">
              <AlertTitle className="flex items-center gap-2 text-sm">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-amber-500" />
                {overdueCount} overdue {overdueCount === 1 ? 'plan' : 'plans'}
              </AlertTitle>
              <AlertDescription className="text-xs text-amber-800/80">
                Some installment periods are past due. Run auto-post or settle the next charge from
                the row.
              </AlertDescription>
            </Alert>
          )}

          {/* ───────────── KPI rail ───────────── */}
          {isLoading ? (
            <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {[0, 1, 2, 3].map((index) => (
                <Card
                  key={index}
                  className="border-zinc-200/50 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-none"
                >
                  <div className="flex flex-col">
                    <div className="flex h-[29px] items-center px-1">
                      <Skeleton className="h-3 w-24 rounded-md bg-zinc-200/80" />
                    </div>
                    <Card className="border-zinc-200/80 bg-white shadow-sm">
                      <CardContent className="flex h-[130px] flex-col justify-between p-4">
                        <Skeleton className="h-9 w-32 rounded-lg" />
                        <Skeleton className="h-3 w-40 rounded" />
                      </CardContent>
                    </Card>
                  </div>
                </Card>
              ))}
            </div>
          ) : (
            <InstallmentStatRail installments={installments} baseCurrency={reportingCurrency} />
          )}

          <Separator className="bg-zinc-200/70" decorative />

          {/* ───────────── Insights (payoff schedule) ───────────── */}
          {!isLoading && !isEmpty && (
            <InstallmentInsights installments={installments} baseCurrency={reportingCurrency} />
          )}

          {/* ───────────── Standing plans (Cards list) ───────────── */}
          <div className="flex flex-col gap-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div
                role="tablist"
                aria-label="Filter installments"
                className="inline-flex w-fit items-center gap-1 rounded-lg border border-zinc-200/70 bg-zinc-50/60 p-1"
              >
                {FILTERS.map((option) => {
                  const isActive = filter === option.value
                  return (
                    <button
                      key={option.value}
                      role="tab"
                      type="button"
                      aria-selected={isActive}
                      onClick={() => startTransition(() => setFilter(option.value))}
                      className={cn(
                        'relative h-8 rounded-md px-4 text-sm font-medium tracking-tight transition-colors',
                        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                        isActive ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
                      )}
                    >
                      {isActive && (
                        <motion.span
                          layoutId="installments-filter-pill"
                          className="absolute inset-0 rounded-md bg-white shadow-sm ring-1 ring-zinc-200/70"
                          transition={
                            reduceMotion
                              ? { duration: 0 }
                              : { type: 'spring', stiffness: 320, damping: 28 }
                          }
                        />
                      )}
                      <span className="relative">{option.label}</span>
                    </button>
                  )
                })}
              </div>
              <span className="text-sm tabular-nums text-muted-foreground">
                {totalShown} of {installments.length} shown
              </span>
            </div>

            <AnimatePresence mode="wait">
              {isLoading ? (
                <motion.div
                  key="loading"
                  initial={reduceMotion ? undefined : { opacity: 0 }}
                  animate={reduceMotion ? undefined : { opacity: 1 }}
                  exit={reduceMotion ? undefined : { opacity: 0 }}
                  className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3"
                >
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
                </motion.div>
              ) : isEmpty ? (
                <motion.div
                  key="empty"
                  initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
                  animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                  exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                  className="flex flex-col items-center gap-5 py-20 text-center"
                >
                  <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-zinc-50 ring-1 ring-zinc-200/70">
                    <Plus className="size-5 text-muted-foreground" />
                  </div>
                  <div className="flex max-w-md flex-col gap-1.5">
                    <p className="text-base font-medium text-foreground">No installments yet</p>
                    <p className="text-sm text-muted-foreground">
                      Settle your first card installment to preview the confirmation sheet and
                      create the setup in one flow.
                    </p>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    onClick={openCreate}
                    className="h-8 px-2.5 text-[13px] shadow-none"
                  >
                    <Plus data-icon="inline-start" className="size-3.5" />
                    Settle installment
                  </Button>
                </motion.div>
              ) : groups.length === 0 ? (
                <motion.div
                  key="filter-empty"
                  initial={reduceMotion ? undefined : { opacity: 0 }}
                  animate={reduceMotion ? undefined : { opacity: 1 }}
                  exit={reduceMotion ? undefined : { opacity: 0 }}
                  className="flex flex-col items-center gap-2 py-16 text-center"
                >
                  <p className="text-sm font-medium text-foreground">Nothing matches this filter</p>
                  <p className="max-w-md text-xs text-muted-foreground">
                    Try a different filter or settle a new installment that fits.
                  </p>
                </motion.div>
              ) : (
                <motion.div
                  key="list"
                  layout
                  initial={reduceMotion ? undefined : { opacity: 0, y: 12 }}
                  animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                  exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                  transition={reduceMotion ? { duration: 0 } : { duration: 0.28 }}
                  className="flex flex-col gap-10"
                >
                  {groups.map((group) => (
                    <section key={group.frequency} aria-label={`${group.label} installments`}>
                      <header className="mb-4 flex items-baseline justify-between gap-4 border-b border-zinc-200/70 pb-2">
                        <div className="flex items-baseline gap-3">
                          <h2 className="text-sm font-medium text-zinc-900">{group.label}</h2>
                          <span className="text-xs text-muted-foreground/70">
                            {group.items.length} {group.items.length === 1 ? 'plan' : 'plans'}
                          </span>
                        </div>
                        {!group.isClosed && group.monthlySubtotal > 0 && (
                          <p className="text-xs text-muted-foreground">
                            {formatMoney(group.monthlySubtotal, 'HKD')}
                            <span className="ml-1 text-muted-foreground/70">/mo equiv.</span>
                          </p>
                        )}
                      </header>

                      <InstallmentCards
                        installments={group.items}
                        accountNameById={accountNameById}
                        onEdit={(installment) => {
                          setActionError(null)
                          setSuccessMessage(null)
                          setEditingInstallment(installment)
                        }}
                      />
                    </section>
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </main>
      </div>

      <InstallmentSettleForm
        open={isFormOpen}
        accounts={accounts}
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
        isSubmitting={settleInstallment.isPending}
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

      <InstallmentEditDialog
        open={editingInstallment !== null}
        installment={editingInstallment}
        isSubmitting={updateInstallment.isPending}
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
