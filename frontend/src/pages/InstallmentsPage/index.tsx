import { useMemo, useState } from 'react'

import {
  InstallmentConfirmationSheet,
  InstallmentSettleForm,
  type InstallmentSettlePreviewData,
  type InstallmentSettleRequestInput,
  useInstallments,
  usePreviewInstallmentSettle,
  useRunInstallmentAutoPost,
  useSettleInstallment,
} from '@/components/installments'
import { Button } from '@/components/ui/Button'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { useListAccountsAccountsGet } from '@/shared/api/generated/endpoints/accounts/accounts'
import { useListCategoriesCategoriesGet } from '@/shared/api/generated/endpoints/categories/categories'
import type { AccountResponse, CategoryResponse, InstallmentResponse } from '@/shared/api/generated/model'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'

function extractArray<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[]
  if (!payload || typeof payload !== 'object') return []

  const record = payload as Record<string, unknown>
  if (Array.isArray(record.items)) return record.items as T[]
  if (Array.isArray(record.data)) return record.data as T[]

  return []
}

function formatMoney(amount: number, currency: string): string {
  const symbol =
    currency === 'HKD'
      ? 'HK$'
      : currency === 'USD'
        ? 'US$'
        : currency === 'CNY'
          ? '¥'
          : currency === 'EUR'
            ? '€'
            : currency === 'GBP'
              ? '£'
              : currency

  return `${symbol} ${amount.toFixed(2)}`
}

function formatDateLabel(value?: string | null): string {
  if (!value) return '—'
  const parsed = new Date(`${value}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) return value

  return new Intl.DateTimeFormat('en-HK', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(parsed)
}

function formatFrequencyLabel(value?: string | null): string {
  if (value === 'weekly') return 'Weekly'
  if (value === 'yearly') return 'Yearly'
  return 'Monthly'
}

function normalizeMonthlyAmount(installment: InstallmentResponse): number {
  const amount = installment.installment_amount
  const frequency = installment.frequency ?? 'monthly'

  if (frequency === 'weekly') return amount * 4.33
  if (frequency === 'yearly') return amount / 12
  return amount
}

function getDueSoonCount(installments: InstallmentResponse[]): number {
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const soon = new Date(today)
  soon.setDate(today.getDate() + 7)

  return installments.filter((installment) => {
    if (!installment.next_due_date) return false
    const due = new Date(`${installment.next_due_date}T00:00:00`)
    return !Number.isNaN(due.getTime()) && due >= today && due <= soon
  }).length
}

function getProgressPercent(installment: InstallmentResponse): number {
  if (installment.installments_total <= 0) return 0
  return Math.min(100, (installment.installments_paid / installment.installments_total) * 100)
}

export function InstallmentsPage() {
  const reduceMotion = useReducedMotion()
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [isSheetOpen, setIsSheetOpen] = useState(false)
  const [activeOnly, setActiveOnly] = useState(false)
  const [draftRequest, setDraftRequest] = useState<InstallmentSettleRequestInput | null>(null)
  const [previewData, setPreviewData] = useState<InstallmentSettlePreviewData | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const { data, isLoading, isError } = useInstallments(activeOnly)
  const { data: accountsRes } = useListAccountsAccountsGet()
  const { data: categoriesRes } = useListCategoriesCategoriesGet()
  const previewInstallment = usePreviewInstallmentSettle()
  const settleInstallment = useSettleInstallment()
  const runAutoPost = useRunInstallmentAutoPost()

  const accounts = useMemo(() => extractArray<AccountResponse>(accountsRes), [accountsRes])
  const categories = useMemo(() => extractArray<CategoryResponse>(categoriesRes), [categoriesRes])

  const accountsById = useMemo(
    () => new Map(accounts.map((account) => [account.id, account])),
    [accounts]
  )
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

  const activeInstallments = useMemo(
    () => installments.filter((installment) => (installment.status ?? 'active') === 'active'),
    [installments]
  )

  const monthlyEquivalent = useMemo(
    () =>
      activeInstallments.reduce((sum, installment) => sum + normalizeMonthlyAmount(installment), 0),
    [activeInstallments]
  )

  const dueSoonCount = useMemo(() => getDueSoonCount(activeInstallments), [activeInstallments])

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

  const previewAccountLabel = draftRequest
    ? accountsById.get(draftRequest.account_id)?.name
    : undefined
  const previewCategoryLabel =
    draftRequest?.category_id
      ? categoriesById.get(draftRequest.category_id)?.name
      : undefined

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-white font-sans text-[16px] font-normal tracking-[-0.01em] text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <main className="px-8 pb-24 pt-12 lg:px-16 lg:pt-20">
        <div className="mx-auto max-w-7xl space-y-20">
          <motion.header
            initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
            animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
            transition={reduceMotion ? { duration: 0 } : { duration: 0.45, ease: 'easeOut' }}
            className="space-y-14"
          >
            <div className="flex flex-wrap items-start justify-between gap-6">
              <div className="max-w-3xl space-y-4">
                <h1 className="text-5xl font-semibold tracking-tight text-zinc-900 lg:text-7xl">
                  Installments
                </h1>
                <p className="text-base text-zinc-500">
                  Convert a card statement balance into a bank-style installment plan, preview the
                  fee allocation and exclusion policy, and persist the confirmation snapshot before
                  anything is written.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  onClick={handleAutoPost}
                  disabled={runAutoPost.isPending}
                  aria-busy={runAutoPost.isPending}
                  className="h-9 px-3 shadow-none"
                >
                  {runAutoPost.isPending ? (
                    <>
                      <Spinner data-icon="inline-start" />
                      Running...
                    </>
                  ) : (
                    'Run Auto Post'
                  )}
                </Button>
                <Button type="button" onClick={openCreate} className="h-9 px-3 shadow-none">
                  Settle Installment
                </Button>
              </div>
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <div className="rounded-2xl border border-zinc-100 p-5">
                <p className="text-sm text-zinc-500">Active plans</p>
                <p className="mt-3 text-4xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                  {activeInstallments.length}
                </p>
              </div>

              <div className="rounded-2xl border border-zinc-100 p-5">
                <p className="text-sm text-zinc-500">Monthly equivalent exposure</p>
                <p className="mt-3 text-4xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                  HK$ {monthlyEquivalent.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
                </p>
              </div>

              <div className="rounded-2xl border border-zinc-100 p-5">
                <p className="text-sm text-zinc-500">Due within 7 days</p>
                <p className="mt-3 text-4xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                  {dueSoonCount}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 pt-4">
              <Button
                type="button"
                variant={activeOnly ? 'default' : 'ghost'}
                onClick={() => setActiveOnly((value) => !value)}
                className="h-9 px-3 shadow-none"
              >
                {activeOnly ? 'Active only' : 'All installments'}
              </Button>

              <Badge variant="outline" className="border-zinc-200 bg-white text-zinc-600">
                Statement conversions restore card balance first, then exclude future charges from analytics.
              </Badge>
            </div>

            <Separator className="bg-zinc-200" />

            {(successMessage || actionError || isError) && (
              <Alert
                variant={actionError || isError ? 'destructive' : 'default'}
                className={
                  actionError || isError
                    ? 'border-red-200 bg-red-50 text-red-700'
                    : 'border-zinc-200 bg-zinc-50 text-zinc-900'
                }
              >
                <AlertTitle>{actionError || isError ? 'Request failed' : 'Updated'}</AlertTitle>
                <AlertDescription>
                  {actionError ??
                    (isError
                      ? 'Failed to load installments. Please refresh and retry.'
                      : successMessage)}
                </AlertDescription>
              </Alert>
            )}
          </motion.header>

          <AnimatePresence mode="wait">
            {isLoading ? (
              <motion.div
                key="loading"
                initial={reduceMotion ? undefined : { opacity: 0 }}
                animate={reduceMotion ? undefined : { opacity: 1 }}
                exit={reduceMotion ? undefined : { opacity: 0 }}
                className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3"
              >
                {[1, 2, 3, 4, 5, 6].map((index) => (
                  <div key={index} className="rounded-2xl bg-white p-7">
                    <Skeleton className="mb-3 h-5 w-1/2 bg-zinc-100" />
                    <Skeleton className="mb-5 h-10 w-2/3 bg-zinc-100" />
                    <Skeleton className="h-4 w-full bg-zinc-100" />
                  </div>
                ))}
              </motion.div>
            ) : installments.length > 0 ? (
              <motion.div
                key="list"
                layout
                initial={reduceMotion ? undefined : { opacity: 0, y: 12 }}
                animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                transition={reduceMotion ? { duration: 0 } : { duration: 0.28 }}
                className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3"
              >
                {installments.map((installment) => {
                  const account = accountsById.get(installment.account_id)
                  const category = installment.category_id
                    ? categoriesById.get(installment.category_id)
                    : undefined
                  const remainingPeriods = Math.max(
                    installment.installments_total - installment.installments_paid,
                    0
                  )
                  const progress = getProgressPercent(installment)
                  const status = installment.status ?? 'active'

                  return (
                    <motion.article
                      key={installment.id}
                      layout
                      className="rounded-3xl border border-zinc-100 bg-white p-7"
                    >
                      <div className="flex items-start justify-between gap-4">
                        <div className="space-y-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <h2 className="text-xl font-semibold tracking-tight text-zinc-900">
                              {installment.name}
                            </h2>
                            <Badge
                              variant="outline"
                              className="border-zinc-200 bg-white text-zinc-600"
                            >
                              {status}
                            </Badge>
                          </div>
                          <p className="text-sm text-zinc-500">
                            {account?.name ?? installment.account_id}
                            {category ? ` · ${category.name}` : ''}
                          </p>
                        </div>

                        <div className="flex flex-col items-end gap-2">
                          <Badge
                            variant="outline"
                            className="border-zinc-200 bg-zinc-50 text-zinc-600"
                          >
                            {formatFrequencyLabel(installment.frequency)}
                          </Badge>
                          {installment.auto_post && (
                            <Badge
                              variant="outline"
                              className="border-zinc-900 bg-zinc-900 text-white"
                            >
                              Auto post
                            </Badge>
                          )}
                          {(installment.exclude_from_budget || installment.exclude_from_ei) && (
                            <Badge
                              variant="outline"
                              className="border-zinc-200 bg-zinc-50 text-zinc-600"
                            >
                              Analytics excluded
                            </Badge>
                          )}
                        </div>
                      </div>

                      <div className="mt-8 flex items-end justify-between gap-4">
                        <div>
                          <p className="text-sm text-zinc-500">Per period</p>
                          <p className="mt-2 text-3xl font-semibold tracking-tight text-zinc-900 tabular-nums">
                            {formatMoney(installment.installment_amount, installment.currency)}
                          </p>
                        </div>

                        <div className="text-right">
                          <p className="text-sm text-zinc-500">Next due</p>
                          <p className="mt-2 text-base font-medium text-zinc-900">
                            {formatDateLabel(installment.next_due_date)}
                          </p>
                        </div>
                      </div>

                      <div className="mt-8 space-y-3">
                        <div className="flex items-center justify-between text-sm">
                          <span className="text-zinc-500">
                            Paid {installment.installments_paid} / {installment.installments_total}
                          </span>
                          <span className="text-zinc-900 tabular-nums">
                            {remainingPeriods} remaining
                          </span>
                        </div>
                        <div className="h-2 overflow-hidden rounded-full bg-zinc-100">
                          <div
                            className="h-full rounded-full bg-zinc-900 transition-[width]"
                            style={{ width: `${progress}%` }}
                          />
                        </div>
                      </div>

                      {installment.notes && (
                        <p className="mt-6 text-sm leading-6 text-zinc-500">{installment.notes}</p>
                      )}
                    </motion.article>
                  )
                })}
              </motion.div>
            ) : (
              <motion.div
                key="empty"
                initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
                animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                className="flex flex-col items-center gap-4 rounded-2xl bg-white py-20 text-center"
              >
                <p className="text-xl font-medium text-zinc-800">No installments yet</p>
                <p className="max-w-md text-sm text-zinc-500">
                  Settle your first card installment to preview the confirmation sheet and create
                  the setup in one flow.
                </p>
                <Button type="button" onClick={openCreate} className="shadow-none">
                  Create first installment
                </Button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </main>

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
    </div>
  )
}
