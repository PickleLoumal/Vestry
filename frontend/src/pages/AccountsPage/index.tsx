import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { AccountVestrySelectionOption } from '@/components/accounts/AccountVestrySelectionOption'
import { AccountsRoster } from '@/components/accounts/AccountsRoster'
import { AccountsSummaryKpiRow } from '@/components/accounts/AccountsSummaryKpiRow'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CategoryMatrixDrilldown } from '@/components/accounts/CategoryMatrixDrilldown'
import {
  CategoryMatrixTable,
  type SelectedMatrixCell,
} from '@/components/accounts/CategoryMatrixTable'
import { MostUsedCardsCarousel } from '@/components/accounts/MostUsedCardsCarousel'
import { setAccountCardArt } from '@/components/accounts/accountCardArt'
import { type AccountCardColor, setAccountCardColor } from '@/components/accounts/accountCardColor'
import {
  ACCOUNT_DEBT_CLASS_OPTIONS,
  ACCOUNT_LIQUIDITY_CLASS_OPTIONS,
  type AccountDebtClass,
  type AccountLiquidityClass,
} from '@/components/accounts/accountClassification'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import {
  QUANT_OVERVIEW_CASH_FLOW_MONTHS,
  useCategoryMatrix,
  useQuantDeepscan,
  useQuantOverviewPeriod,
} from '@/components/transactions/api'
import { addCalendarMonths, formatLocalDate } from '@/components/transactions/periodRange'
import { Button, workspaceAddButtonClassName } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Textarea } from '@/components/ui/textarea'
import {
  VestrySearchableSelection,
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import {
  WORKSPACE_FORM_OVERLAY_CLASS,
  workspaceAccountFormControlClassName as accountFormControlClassName,
  workspaceAccountFormSelectTriggerClassName as accountFormSelectTriggerClassName,
  workspaceAccountFormStyles,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import {
  useCreateAccountAccountsPost,
  useListAccountsAccountsGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api'
import {
  type AccountCreateRequest,
  type AccountListResponse,
  type AccountResponse,
  type AccountUpdateRequest,
  customFetch,
} from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMinorUnits,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'
import {
  Archive03Icon,
  ArchiveRestoreIcon,
  Cancel01Icon,
  Database01Icon,
  Delete02Icon,
  PlusSignIcon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

import {
  CreateAccountMorphingForm,
  type CreateAccountMorphingSubmitData,
} from './CreateAccountMorphingForm'
import { normalizeOpeningBalanceForAccountType } from './accountSemantics'

/** Months of history requested for the category x month matrix. */
const ACCOUNTS_MATRIX_MONTHS = 12

const CURRENCIES = currencyCodes as string[]

/** UI account kind maps directly to the backend primary account type. */
type AccountKind = 'asset' | 'liability' | 'credit_card'

const ACCOUNT_KIND_OPTIONS = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liability' },
  { value: 'credit_card', label: 'Credit card' },
] as const

function accountKindFromAccount(account: AccountResponse | null | undefined): AccountKind {
  if (account?.type === 'credit_card') return 'credit_card'
  if (account?.type === 'liability') return 'liability'
  return 'asset'
}

function accountTypeFromKind(kind: AccountKind): AccountKind {
  return kind
}

function rollingMonthDates(timezone: string): { start: string; end: string } {
  const end = getLocalDateKey(new Date(), timezone)
  const [year, month, day] = end.split('-').map(Number)
  const endDate = new Date(year, month - 1, day)
  return { start: formatLocalDate(addCalendarMonths(endDate, -1)), end }
}

const AUTOPAY_MODE_OPTIONS = [
  { value: 'off', label: 'Off' },
  { value: 'minimum_due', label: 'Minimum due' },
  { value: 'statement_balance', label: 'Statement balance' },
  { value: 'full_balance', label: 'Full balance' },
] as const

const MINIMUM_PAYMENT_RULE_OPTIONS = [
  { value: 'issuer_default', label: 'From issuer statement' },
  { value: 'fixed_amount', label: 'Fixed amount' },
] as const

type MinimumPaymentRule = 'issuer_default' | 'fixed_amount'
type CreditCardProfilePayload = NonNullable<AccountCreateRequest['credit_card']> & {
  default_funding_account_id?: string
}
type CreditCardProfileWithFunding = NonNullable<AccountResponse['credit_card']> & {
  default_funding_account_id?: string | null
}
type SeedStatementPayload = {
  statement_balance: number
  closing_date: string
  due_date: string
  minimum_due: number
}

type AccountCreatePayload = AccountCreateRequest
type AccountUpdatePayload = AccountUpdateRequest

function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message
  return 'Request failed, please try again'
}

function parseOptionalNumber(value: string): number | undefined {
  if (!value.trim()) return undefined
  const parsed = Number.parseFloat(value)
  return Number.isFinite(parsed) ? parsed : undefined
}

function currencyPrecisionError(field: string, currency: string): string {
  const digits = currencyMinorUnits(currency)
  return `${field} must use at most ${digits} decimal places for ${currency}.`
}

function parseCurrencyFormAmount(
  value: string,
  currency: string,
  field: string
): { value: number | undefined; error: string | null } {
  if (!value.trim()) return { value: undefined, error: null }
  const wireAmount = currencyAmountInputToWire(value, currency)
  if (wireAmount === null) {
    return { value: undefined, error: currencyPrecisionError(field, currency) }
  }
  return { value: Number(wireAmount), error: null }
}

function normalizeMinimumPaymentRule(value: string | null | undefined): MinimumPaymentRule {
  return value === 'fixed_amount' ? 'fixed_amount' : 'issuer_default'
}

export function AccountsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const timezone = useProfileTimezone()
  const [accountModal, setAccountModal] = useState<'create' | AccountResponse | null>(null)
  const [selectedCell, setSelectedCell] = useState<SelectedMatrixCell | null>(null)
  const [archivedOpen, setArchivedOpen] = useState(false)
  const [archivedPendingId, setArchivedPendingId] = useState<string | null>(null)
  const [archivedDeleteAccount, setArchivedDeleteAccount] = useState<AccountResponse | null>(null)
  const [archivedError, setArchivedError] = useState<string | null>(null)

  const {
    currency: reportingCurrency,
    ledger: canonicalLedger,
    isLoading: reportingCurrencyLoading,
  } = useReportingCurrency()

  const accountsQuery = useListAccountsAccountsGet()
  const { data: accountsRes } = accountsQuery
  const accounts = accountsRes?.data ?? []
  const archivedAccountsQuery = useQuery({
    queryKey: ['accounts', 'archived'],
    queryFn: () => customFetch<AccountListResponse>('/accounts/?archived=true'),
    enabled: archivedOpen,
  })
  const archivedAccounts = archivedAccountsQuery.data?.data ?? []

  const { data: quantReport } = useQuantDeepscan({
    cashFlowMonths: QUANT_OVERVIEW_CASH_FLOW_MONTHS,
  })
  const rollingMonth = useMemo(() => rollingMonthDates(timezone), [timezone])
  const { data: overviewPeriod } = useQuantOverviewPeriod(rollingMonth.start, rollingMonth.end)

  const {
    data: matrixReport,
    isLoading: matrixLoading,
    isError: matrixError,
  } = useCategoryMatrix({ months: ACCOUNTS_MATRIX_MONTHS })

  const createAccount = useCreateAccountAccountsPost()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()

  async function restoreArchivedAccount(account: AccountResponse) {
    setArchivedError(null)
    setArchivedPendingId(account.id)
    try {
      await customFetch(`/accounts/${account.id}/restore`, { method: 'POST' })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['/accounts/'] }),
        queryClient.invalidateQueries({ queryKey: ['accounts', 'archived'] }),
      ])
    } catch (error) {
      setArchivedError(error instanceof Error ? error.message : 'Failed to restore account.')
    } finally {
      setArchivedPendingId(null)
    }
  }

  async function permanentlyDeleteArchivedAccount() {
    if (!archivedDeleteAccount) return
    setArchivedError(null)
    setArchivedPendingId(archivedDeleteAccount.id)
    try {
      await customFetch(`/accounts/${archivedDeleteAccount.id}`, { method: 'DELETE' })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['/accounts/'] }),
        queryClient.invalidateQueries({ queryKey: ['accounts', 'archived'] }),
      ])
      setArchivedDeleteAccount(null)
    } catch (error) {
      setArchivedError(
        error instanceof Error
          ? error.message
          : 'This account still has active financial history or dependencies.'
      )
    } finally {
      setArchivedPendingId(null)
    }
  }

  const dialogOpen = accountModal !== null && canonicalLedger !== null

  /** Hero band model — derived from accounts + Quant deepscan totals. */
  const heroModel = useMemo(() => {
    if (!reportingCurrency) return null
    return { reportingCurrency }
  }, [reportingCurrency])

  const netWorth = quantReport?.metrics?.net_worth
  const liquidAssets = netWorth?.financial_structure?.liquid_assets ?? null
  const totalLiabilities =
    typeof netWorth?.total_liabilities === 'number' ? netWorth.total_liabilities : null
  const totalAssets = typeof netWorth?.total_assets === 'number' ? netWorth.total_assets : null
  const periodChange = overviewPeriod?.net_worth.percentage_change ?? null
  const assetAccountCount = accounts.filter((a) => a.type === 'asset').length
  const liabilityAccountCount = accounts.filter(
    (a) => a.type === 'liability' || a.type === 'credit_card'
  ).length

  return (
    <div className="vestry-compact-typography flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        className="vestry-type-normal"
        breadcrumbs={[{ label: 'Accounts' }]}
        actions={
          canonicalLedger ? (
            <>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="text-[12px]"
                onClick={() => {
                  setArchivedError(null)
                  setArchivedOpen(true)
                }}
              >
                <HugeiconsIcon icon={Archive03Icon} size={14} strokeWidth={1.7} aria-hidden />
                Archived
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className={workspaceAddButtonClassName}
                onClick={() => setAccountModal('create')}
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                New account
              </Button>
            </>
          ) : null
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container mx-auto flex min-h-full w-full max-w-[1600px] flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Accounts workspace"
        >
          <h1 className="sr-only">Accounts</h1>

          {reportingCurrencyLoading || (canonicalLedger && !reportingCurrency) ? (
            <div
              className="flex flex-1 items-center justify-center text-sm text-zinc-400"
              role="status"
            >
              Loading financial settings…
            </div>
          ) : !canonicalLedger ? (
            <div
              className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center"
              role="status"
            >
              <HugeiconsIcon
                icon={Database01Icon}
                size={20}
                strokeWidth={1.6}
                className="text-zinc-500"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-zinc-500">
                  System not initialized
                </p>
                <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                  Refresh the page or sign in again to restore your canonical ledger.
                </p>
              </div>
            </div>
          ) : accountsQuery.isError ? (
            <div
              className="flex flex-1 flex-col items-center justify-center gap-3 text-sm text-zinc-500"
              role="alert"
            >
              <p>Could not load accounts. Please try again.</p>
              <Button
                variant="outline"
                size="sm"
                disabled={accountsQuery.isFetching}
                onClick={() => void accountsQuery.refetch()}
              >
                Retry
              </Button>
            </div>
          ) : accountsQuery.isPending ? (
            <div
              className="flex flex-1 items-center justify-center text-sm text-zinc-400"
              role="status"
            >
              Loading accounts…
            </div>
          ) : accounts.length === 0 ? (
            <div
              className="flex flex-1 flex-col items-center justify-center gap-4 pb-[18vh] text-center"
              role="status"
            >
              <HugeiconsIcon
                icon={WalletCardsIcon}
                size={20}
                strokeWidth={1.6}
                className="text-zinc-500"
                aria-hidden
              />
              <div className="flex max-w-sm flex-col gap-1.5">
                <p className="text-[13px] tracking-[-0.01em] text-zinc-500">No accounts yet</p>
                <p className="text-[13px] tracking-[-0.01em] text-zinc-400">
                  Create your first account to start building the overview.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAccountModal('create')}
                className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
              >
                <HugeiconsIcon
                  icon={PlusSignIcon}
                  size={14}
                  strokeWidth={1.8}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                Create account
              </button>
            </div>
          ) : heroModel ? (
            <>
              <AccountsSummaryKpiRow
                reportingCurrency={heroModel.reportingCurrency}
                netWorth={netWorth?.net_worth ?? null}
                liquidAssets={liquidAssets}
                totalLiabilities={totalLiabilities}
                totalAssets={totalAssets}
                accountCount={accounts.length}
                assetAccountCount={assetAccountCount}
                liabilityAccountCount={liabilityAccountCount}
                periodChange={periodChange}
              />

              <MostUsedCardsCarousel accounts={accounts} />

              <section aria-label="Accounts" className="flex min-w-0 flex-col gap-6">
                <AccountsRoster
                  accounts={accounts}
                  reportingCurrency={heroModel.reportingCurrency}
                />
              </section>

              <section
                aria-label="Cash flow matrix"
                className="flex min-h-[240px] min-w-0 flex-1 flex-col"
              >
                <CategoryMatrixTable
                  data={matrixReport}
                  reportingCurrency={heroModel.reportingCurrency}
                  isLoading={matrixLoading}
                  isError={matrixError}
                  selectedCell={
                    selectedCell
                      ? { categoryId: selectedCell.categoryId, period: selectedCell.period }
                      : null
                  }
                  onSelectCell={setSelectedCell}
                  onAddTransaction={() => navigate('/transactions?new=1')}
                />
              </section>

              <CategoryMatrixDrilldown
                selected={selectedCell}
                reportingCurrency={heroModel.reportingCurrency}
                onClose={() => setSelectedCell(null)}
              />
            </>
          ) : null}
        </main>
      </div>

      <Dialog
        open={archivedOpen}
        onOpenChange={(next) => {
          if (archivedPendingId) return
          setArchivedOpen(next)
          if (!next) setArchivedError(null)
        }}
      >
        <DialogContent
          className="w-[calc(100%-2rem)] max-w-[560px] gap-0 overflow-hidden p-0"
          overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
        >
          <DialogHeader className="space-y-1.5 px-5 pb-4 pt-5 text-left">
            <DialogTitle className="text-[14px] font-medium tracking-[-0.02em] text-zinc-950">
              Archived accounts
            </DialogTitle>
            <DialogDescription className="text-[13px] leading-5 text-zinc-500">
              Archived accounts stay out of balances and account pickers until restored.
            </DialogDescription>
          </DialogHeader>
          <div className="max-h-[420px] overflow-y-auto px-5">
            {archivedAccountsQuery.isLoading ? (
              <p className="py-8 text-center text-sm text-zinc-400">Loading…</p>
            ) : archivedAccountsQuery.isError ? (
              <p role="alert" className="py-8 text-center text-sm text-red-600">
                Archived accounts could not be loaded.
              </p>
            ) : archivedAccounts.length === 0 ? (
              <div className="flex min-h-40 flex-col items-center justify-center text-center">
                <HugeiconsIcon
                  icon={Archive03Icon}
                  size={22}
                  strokeWidth={1.5}
                  className="mb-2 text-zinc-300"
                  aria-hidden
                />
                <p className="text-sm font-medium text-zinc-700">No archived accounts</p>
              </div>
            ) : (
              <ul className="divide-y divide-zinc-100">
                {archivedAccounts.map((account) => {
                  const pending = archivedPendingId === account.id
                  return (
                    <li
                      key={account.id}
                      className="flex min-h-[64px] items-center justify-between gap-4 py-3"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-zinc-800">{account.name}</p>
                        <p className="mt-0.5 text-xs text-zinc-400">{account.currency_code}</p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={pending}
                          onClick={() => void restoreArchivedAccount(account)}
                        >
                          <HugeiconsIcon
                            icon={ArchiveRestoreIcon}
                            size={14}
                            strokeWidth={1.6}
                            aria-hidden
                          />
                          Restore
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          className="text-zinc-400 hover:text-red-600"
                          aria-label={`Delete ${account.name} permanently`}
                          disabled={pending}
                          onClick={() => setArchivedDeleteAccount(account)}
                        >
                          <HugeiconsIcon
                            icon={Delete02Icon}
                            size={14}
                            strokeWidth={1.6}
                            aria-hidden
                          />
                        </Button>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
          {archivedError ? (
            <p role="alert" className="px-5 pt-3 text-[12px] leading-5 text-red-600">
              {archivedError}
            </p>
          ) : null}
          <DialogFooter className="px-5 py-3">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={archivedPendingId !== null}
              onClick={() => setArchivedOpen(false)}
            >
              Done
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={archivedDeleteAccount !== null}
        onOpenChange={(next) => {
          if (!next && !archivedPendingId) setArchivedDeleteAccount(null)
        }}
      >
        <AlertDialogContent className="w-[min(92vw,440px)] max-w-none gap-0 rounded-[18px] p-0">
          <AlertDialogHeader className="space-y-1.5 px-5 pb-3 pt-5 text-left">
            <AlertDialogTitle className="text-[14px] font-medium text-zinc-950">
              Delete archived account?
            </AlertDialogTitle>
            <AlertDialogDescription className="text-[13px] leading-5 text-zinc-500">
              {archivedDeleteAccount?.name} will be permanently removed. Posted history and active
              dependencies will still block deletion.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter className="flex-row justify-end gap-2 border-t border-zinc-100 px-5 py-3 sm:space-x-0">
            <AlertDialogCancel asChild>
              <Button type="button" variant="outline" size="sm" disabled={!!archivedPendingId}>
                Cancel
              </Button>
            </AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                type="button"
                variant="destructive"
                size="sm"
                disabled={!!archivedPendingId}
                onClick={(event) => {
                  event.preventDefault()
                  void permanentlyDeleteArchivedAccount()
                }}
              >
                Delete permanently
              </Button>
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Dialog
        open={dialogOpen}
        onOpenChange={(open) => {
          if (!open) setAccountModal(null)
        }}
      >
        <DialogContent
          showClose={false}
          className={cn(
            'flex max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] flex-col gap-0 overflow-hidden p-0',
            accountModal === 'create'
              ? 'max-w-[384px] rounded-3xl border bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_12px_36px_-16px_rgba(0,0,0,0.22)] supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle] sm:supports-[corner-shape:squircle]:rounded-[32.4px]'
              : 'max-w-[640px]'
          )}
          overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
        >
          {accountModal === 'create' ? (
            <>
              <DialogTitle className="sr-only">New account</DialogTitle>
              <DialogDescription className="sr-only">
                Add an account to your ledger.
              </DialogDescription>
            </>
          ) : (
            <DialogHeader className={workspaceAccountFormStyles.header}>
              <DialogTitle className={workspaceAccountFormStyles.title}>Edit account</DialogTitle>
              <DialogDescription className={workspaceAccountFormStyles.description}>
                Update account metadata. Balance is not changed here.
              </DialogDescription>
              <DialogClose asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="Close"
                  className={workspaceAccountFormStyles.close}
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
                </Button>
              </DialogClose>
            </DialogHeader>
          )}
          {accountModal && canonicalLedger ? (
            <AccountForm
              key={accountModal === 'create' ? 'create' : accountModal.id}
              account={accountModal === 'create' ? null : accountModal}
              accounts={accounts}
              onSubmit={async (data) => {
                try {
                  if (accountModal === 'create') {
                    const createPayload: AccountCreatePayload = {
                      name: data.name,
                      account_type: data.accountType,
                      currency_code: data.currencyCode,
                      opening_balance: data.openingBalance,
                      opening_balance_as_of: data.openingBalanceAsOf,
                      include_net_worth: data.includeNetWorth,
                      liquidity_class: data.liquidityClass,
                      debt_class: data.debtClass,
                      notes: data.notes,
                      card_network: data.cardNetwork,
                      card_last4: data.cardLast4,
                      credit_card:
                        data.accountType === 'credit_card' ? (data.creditCard ?? null) : null,
                      seed_statement:
                        data.accountType === 'credit_card' ? (data.seedStatement ?? null) : null,
                    }
                    const created = await createAccount.mutateAsync({
                      data: createPayload,
                    })
                    if (data.cardColor && typeof created.account?.id === 'string') {
                      setAccountCardColor(created.account.id, data.cardColor)
                    }
                    if (data.cardArtId && typeof created.account?.id === 'string') {
                      try {
                        setAccountCardArt(created.account.id, data.cardArtId)
                      } catch {
                        toast.error(
                          'Account created, but the card design could not be saved on this device.'
                        )
                      }
                    }
                  } else {
                    const updatePayload: AccountUpdatePayload = {
                      name: data.name,
                      account_type: data.accountType,
                      currency_code: data.currencyCode,
                      include_net_worth: data.includeNetWorth,
                      liquidity_class: data.liquidityClass,
                      debt_class: data.debtClass,
                      notes: data.notes,
                      card_network: data.cardNetwork,
                      card_last4: data.cardLast4,
                      credit_card:
                        data.accountType === 'credit_card' ? (data.creditCard ?? null) : null,
                    }
                    await updateAccount.mutateAsync({
                      accountId: accountModal.id,
                      data: updatePayload,
                    })
                  }
                  await invalidateLedgerDerivedQueries(queryClient)
                  setAccountModal(null)
                } catch (error) {
                  alert(getErrorMessage(error))
                }
              }}
              onCancel={() => setAccountModal(null)}
            />
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  )
}

const CARD_NETWORK_OPTIONS = [
  { value: 'generic', label: 'Default' },
  { value: 'visa', label: 'Visa' },
  { value: 'mastercard', label: 'Mastercard' },
  { value: 'amex', label: 'Amex' },
  { value: 'unionpay', label: 'UnionPay' },
  { value: 'jcb', label: 'JCB' },
] as const

type CardNetworkOption = (typeof CARD_NETWORK_OPTIONS)[number]['value']

function isCardNetworkOption(value: string | null | undefined): value is CardNetworkOption {
  return CARD_NETWORK_OPTIONS.some((option) => option.value === value)
}

/** Compact brand marks for the dense account-form card-brand menu. */
function cardBrandLogoClassName(network: CardNetworkOption): string | undefined {
  if (network === 'generic') return undefined
  // Amex/JCB wordmarks sit small in their viewBox — give them a touch more height.
  if (network === 'amex' || network === 'jcb') return 'h-4 w-auto'
  if (network === 'visa') return 'h-3 w-auto'
  return 'h-3.5 w-auto'
}

function CardBrandMark({
  network,
  muted = false,
}: {
  network: CardNetworkOption
  muted?: boolean
}) {
  return (
    <AccountNetworkMark
      account={{ card_network: network }}
      muted={muted}
      iconSize={15}
      className={cardBrandLogoClassName(network)}
    />
  )
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: form owns both generic-account and credit-card profile inputs.
export function AccountForm({
  account,
  accounts,
  onSubmit,
  onCancel,
}: {
  account: AccountResponse | null
  accounts: AccountResponse[]
  onSubmit: (data: {
    name: string
    accountType: AccountKind
    currencyCode: string
    openingBalance?: number
    openingBalanceAsOf?: string
    includeNetWorth?: boolean
    liquidityClass?: AccountLiquidityClass | null
    debtClass?: AccountDebtClass | null
    notes?: string
    cardNetwork: CardNetworkOption
    cardLast4?: string | null
    cardColor?: AccountCardColor
    cardArtId?: string | null
    creditCard?: CreditCardProfilePayload
    seedStatement?: SeedStatementPayload
  }) => void
  onCancel: () => void
}) {
  const { currency: reportingCurrency } = useReportingCurrency()
  const timezone = useProfileTimezone()
  const [name, setName] = useState(account?.name ?? '')
  const [accountKind, setAccountKind] = useState<AccountKind>(() => accountKindFromAccount(account))
  const accountType = accountTypeFromKind(accountKind)
  const [cardNetwork, setCardNetwork] = useState<CardNetworkOption>(() =>
    isCardNetworkOption(account?.card_network) ? account.card_network : 'generic'
  )
  const [cardLast4, setCardLast4] = useState(account?.card_last4 ?? '')
  const [currencyCode, setCurrencyCode] = useState(
    account?.currency_code ?? reportingCurrency ?? ''
  )
  const [openingBalance, setOpeningBalance] = useState(
    account ? String(account.current_balance) : '0'
  )
  const [openingBalanceAsOf, setOpeningBalanceAsOf] = useState(
    account?.opening_balance_as_of ?? getLocalDateKey(new Date(), timezone)
  )
  const [includeNetWorth, setIncludeNetWorth] = useState(account?.include_net_worth ?? true)
  const [liquidityClass, setLiquidityClass] = useState<AccountLiquidityClass>(
    account?.liquidity_class ?? 'unclassified'
  )
  const [debtClass, setDebtClass] = useState<AccountDebtClass>(
    account?.debt_class ?? 'unclassified'
  )
  const [notes, setNotes] = useState(account?.notes ?? '')
  const [creditLimit, setCreditLimit] = useState(
    account?.credit_card?.credit_limit != null
      ? formatCurrencyAmountForWire(account.credit_card.credit_limit, account.currency_code)
      : ''
  )
  const [statementDay, setStatementDay] = useState(
    account?.credit_card?.statement_day != null ? String(account.credit_card.statement_day) : ''
  )
  const [paymentDueDay, setPaymentDueDay] = useState(
    account?.credit_card?.payment_due_day != null ? String(account.credit_card.payment_due_day) : ''
  )
  const [autopayMode, setAutopayMode] = useState<
    'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
  >(account?.credit_card?.autopay_mode ?? 'off')
  const [minimumPaymentRule, setMinimumPaymentRule] = useState<MinimumPaymentRule>(
    normalizeMinimumPaymentRule(account?.credit_card?.minimum_payment_rule)
  )
  const [minimumPaymentFixedAmount, setMinimumPaymentFixedAmount] = useState(
    account?.credit_card?.minimum_payment_fixed_amount != null
      ? formatCurrencyAmountForWire(
          account.credit_card.minimum_payment_fixed_amount,
          account.currency_code
        )
      : ''
  )
  const [defaultFundingAccountId, setDefaultFundingAccountId] = useState(
    (account?.credit_card as CreditCardProfileWithFunding | undefined)
      ?.default_funding_account_id ?? 'none'
  )
  const [seedStatementBalance, setSeedStatementBalance] = useState('')
  const [seedClosingDate, setSeedClosingDate] = useState('')
  const [seedDueDate, setSeedDueDate] = useState('')
  const [seedMinimumDue, setSeedMinimumDue] = useState('')
  const [moneyError, setMoneyError] = useState<string | null>(null)
  const [typeMenuOpen, setTypeMenuOpen] = useState(false)
  const [cardBrandMenuOpen, setCardBrandMenuOpen] = useState(false)
  const [minPaymentRuleMenuOpen, setMinPaymentRuleMenuOpen] = useState(false)
  const [fundingAccountMenuOpen, setFundingAccountMenuOpen] = useState(false)
  const nameInputId = useId()
  const openingBalanceInputId = useId()
  const openingBalanceAsOfInputId = useId()
  const notesInputId = useId()
  const includeNetWorthId = useId()
  const isCreditCard = accountKind === 'credit_card'
  const fundingAccounts = accounts.filter((candidate) => candidate.type === 'asset')
  const selectedFundingAccount = fundingAccounts.find(
    (candidate) => candidate.id === defaultFundingAccountId
  )
  const userCurrencyCodes = useMemo(() => {
    const seen = new Set<string>()
    const codes: string[] = []
    for (const raw of [reportingCurrency, ...accounts.map((item) => item.currency_code)]) {
      const code = raw?.trim().toUpperCase() ?? ''
      if (!code || seen.has(code) || !CURRENCIES.includes(code)) continue
      seen.add(code)
      codes.push(code)
    }
    return codes
  }, [accounts, reportingCurrency])
  const normalizedCardLast4 = cardLast4.trim() || null
  const moneyStep = currencyInputStep(currencyCode)
  const moneyPlaceholder = formatCurrencyAmountForWire(0, currencyCode)

  useEffect(() => {
    if (!account && !currencyCode && reportingCurrency) setCurrencyCode(reportingCurrency)
  }, [account, currencyCode, reportingCurrency])

  const handleMoneyInvalid = (field: string, value: string) => {
    if (value.trim() && currencyAmountInputToWire(value, currencyCode) === null) {
      setMoneyError(currencyPrecisionError(field, currencyCode))
    }
  }

  if (!account) {
    return (
      <CreateAccountMorphingForm
        accounts={accounts}
        onSubmit={onSubmit as (data: CreateAccountMorphingSubmitData) => void | Promise<void>}
      />
    )
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        setMoneyError(null)
        const moneyInputs = [
          parseCurrencyFormAmount(creditLimit, currencyCode, 'Credit limit'),
          parseCurrencyFormAmount(
            minimumPaymentFixedAmount,
            currencyCode,
            'Fixed minimum payment amount'
          ),
          parseCurrencyFormAmount(seedStatementBalance, currencyCode, 'Statement balance'),
          parseCurrencyFormAmount(seedMinimumDue, currencyCode, 'Minimum due'),
          parseCurrencyFormAmount(openingBalance, currencyCode, 'Opening balance'),
        ]
        const invalidMoney = moneyInputs.find((result) => result.error !== null)
        if (invalidMoney?.error) {
          setMoneyError(invalidMoney.error)
          return
        }
        const [
          parsedCreditLimit,
          parsedMinimumPaymentFixedAmount,
          parsedSeedStatementBalance,
          parsedSeedMinimumDue,
          parsedOpeningBalance,
        ] = moneyInputs.map((result) => result.value)
        const seedFields = [
          seedStatementBalance.trim(),
          seedMinimumDue.trim(),
          seedClosingDate.trim(),
          seedDueDate.trim(),
        ]
        const hasAnySeedField = seedFields.some(Boolean)
        const shouldCreateSeedStatement = !account && isCreditCard && hasAnySeedField
        if (shouldCreateSeedStatement && seedFields.some((value) => !value)) {
          setMoneyError('Complete all previous statement fields or leave all of them blank.')
          return
        }
        if (
          shouldCreateSeedStatement &&
          parsedSeedStatementBalance != null &&
          parsedSeedMinimumDue != null &&
          parsedSeedMinimumDue > parsedSeedStatementBalance
        ) {
          setMoneyError('Minimum due cannot exceed the statement balance.')
          return
        }
        if (shouldCreateSeedStatement && seedDueDate <= seedClosingDate) {
          setMoneyError('Due date must be after the statement closing date.')
          return
        }
        const creditCardPayload = isCreditCard
          ? {
              // Issuer is no longer editable here; preserve any existing value so
              // AccountCardFace matching is not wiped on save.
              ...(account?.credit_card?.issuer ? { issuer: account.credit_card.issuer } : {}),
              credit_limit: parsedCreditLimit,
              statement_day: parseOptionalNumber(statementDay),
              payment_due_day: parseOptionalNumber(paymentDueDay),
              autopay_mode: autopayMode,
              minimum_payment_rule: minimumPaymentRule,
              minimum_payment_fixed_amount: parsedMinimumPaymentFixedAmount,
              default_funding_account_id:
                defaultFundingAccountId === 'none' ? undefined : defaultFundingAccountId,
            }
          : undefined
        const seedStatementPayload =
          !account &&
          isCreditCard &&
          shouldCreateSeedStatement &&
          parsedSeedStatementBalance != null &&
          seedClosingDate &&
          seedDueDate &&
          parsedSeedMinimumDue != null
            ? {
                statement_balance: parsedSeedStatementBalance,
                closing_date: seedClosingDate,
                due_date: seedDueDate,
                minimum_due: parsedSeedMinimumDue,
              }
            : undefined
        onSubmit({
          name: name.trim(),
          accountType,
          currencyCode,
          openingBalance: normalizeOpeningBalanceForAccountType(
            accountType,
            parsedOpeningBalance ?? 0
          ),
          openingBalanceAsOf: !account ? openingBalanceAsOf : undefined,
          includeNetWorth,
          liquidityClass: accountType === 'asset' ? liquidityClass : null,
          debtClass: accountType === 'liability' ? debtClass : null,
          notes: notes || undefined,
          cardNetwork,
          cardLast4: normalizedCardLast4,
          creditCard: creditCardPayload,
          seedStatement: seedStatementPayload,
        })
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className={workspaceAccountFormStyles.body}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-2 sm:col-span-2">
            <Label htmlFor={nameInputId} className={workspaceFormLabelClassName}>
              Account name
            </Label>
            <Input
              id={nameInputId}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Chase Checking"
              required
              autoComplete="off"
              className={accountFormControlClassName}
            />
          </div>

          <div className="flex flex-col gap-2">
            <Label className={workspaceFormLabelClassName}>Type</Label>
            <Popover open={typeMenuOpen} onOpenChange={setTypeMenuOpen}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  id="account-type-select"
                  aria-label="Type"
                  aria-expanded={typeMenuOpen}
                  className={cn('flex w-full items-center', accountFormSelectTriggerClassName)}
                >
                  <span className="min-w-0 flex-1 truncate">
                    {ACCOUNT_KIND_OPTIONS.find((option) => option.value === accountKind)?.label ??
                      'Select type'}
                  </span>
                  <HugeiconsIcon
                    icon={ArrowDown01Icon}
                    size={13}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                </button>
              </PopoverTrigger>
              <VestrySelectionMenuContent
                align="start"
                side="bottom"
                sideOffset={6}
                className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
              >
                {ACCOUNT_KIND_OPTIONS.map((option) => (
                  <VestrySelectionMenuOption
                    key={option.value}
                    label={option.label}
                    selected={option.value === accountKind}
                    onSelect={() => {
                      setAccountKind(option.value)
                      setTypeMenuOpen(false)
                    }}
                  />
                ))}
              </VestrySelectionMenuContent>
            </Popover>
          </div>

          <div className="flex flex-col gap-2">
            <Label className={workspaceFormLabelClassName}>Currency</Label>
            <CurrencyPicker
              id="currency-select"
              ariaLabel="Currency"
              variant="settings"
              currencyCodes={CURRENCIES}
              userCurrencyCodes={userCurrencyCodes}
              value={currencyCode}
              onValueChange={(nextCurrency) => {
                setCurrencyCode(nextCurrency)
                setMoneyError(null)
              }}
              triggerClassName={cn(
                accountFormSelectTriggerClassName,
                'w-full min-w-0 gap-2 px-2.5 font-normal'
              )}
            />
          </div>

          {accountKind === 'asset' ? (
            <div className="flex flex-col gap-2">
              <Label className={workspaceFormLabelClassName}>Liquidity</Label>
              <VestrySearchableSelection
                id="liquidity-class-select"
                ariaLabel="Liquidity classification"
                value={liquidityClass}
                onValueChange={(value) => setLiquidityClass(value as AccountLiquidityClass)}
                options={[...ACCOUNT_LIQUIDITY_CLASS_OPTIONS]}
                placeholder="Classify liquidity"
                searchPlaceholder="Search liquidity class"
                emptyText="No liquidity class found"
                triggerClassName={accountFormSelectTriggerClassName}
              />
            </div>
          ) : null}

          {accountKind === 'liability' ? (
            <div className="flex flex-col gap-2">
              <Label className={workspaceFormLabelClassName}>Debt type</Label>
              <VestrySearchableSelection
                id="debt-class-select"
                ariaLabel="Debt classification"
                value={debtClass}
                onValueChange={(value) => setDebtClass(value as AccountDebtClass)}
                options={[...ACCOUNT_DEBT_CLASS_OPTIONS]}
                placeholder="Classify debt"
                searchPlaceholder="Search debt class"
                emptyText="No debt class found"
                triggerClassName={accountFormSelectTriggerClassName}
              />
            </div>
          ) : null}

          <div className="flex flex-col gap-2">
            <Label className={workspaceFormLabelClassName}>Card brand</Label>
            <Popover open={cardBrandMenuOpen} onOpenChange={setCardBrandMenuOpen}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  id="card-network-select"
                  aria-label="Card brand"
                  aria-expanded={cardBrandMenuOpen}
                  className={cn(
                    'flex w-full items-center gap-2',
                    accountFormSelectTriggerClassName
                  )}
                >
                  <span className="flex w-6 shrink-0 items-center justify-center">
                    <CardBrandMark network={cardNetwork} />
                  </span>
                  <span className="min-w-0 flex-1 truncate">
                    {CARD_NETWORK_OPTIONS.find((option) => option.value === cardNetwork)?.label ??
                      'Card network'}
                  </span>
                  <HugeiconsIcon
                    icon={ArrowDown01Icon}
                    size={13}
                    strokeWidth={1.7}
                    className="shrink-0 text-zinc-400"
                    aria-hidden
                  />
                </button>
              </PopoverTrigger>
              <VestrySelectionMenuContent
                align="start"
                side="bottom"
                sideOffset={6}
                className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
              >
                {CARD_NETWORK_OPTIONS.map((option) => (
                  <VestrySelectionMenuOption
                    key={option.value}
                    label={
                      <span className="flex min-w-0 items-center gap-2">
                        <span className="flex w-6 shrink-0 items-center justify-center">
                          <CardBrandMark network={option.value} muted />
                        </span>
                        <span className="truncate">{option.label}</span>
                      </span>
                    }
                    selected={option.value === cardNetwork}
                    onSelect={() => {
                      setCardNetwork(option.value)
                      setCardBrandMenuOpen(false)
                    }}
                  />
                ))}
              </VestrySelectionMenuContent>
            </Popover>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="card-last4-input" className={workspaceFormLabelClassName}>
              Last 4 digits
            </Label>
            <Input
              id="card-last4-input"
              value={cardLast4}
              onChange={(event) => setCardLast4(event.target.value.replace(/\D/g, '').slice(0, 4))}
              placeholder="1234"
              inputMode="numeric"
              maxLength={4}
              autoComplete="off"
              className={accountFormControlClassName}
            />
          </div>
        </div>

        {isCreditCard ? (
          <div className="flex flex-col gap-2">
            <h3 className="text-sm font-medium text-zinc-950">Credit card profile</h3>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-limit" className={workspaceFormLabelClassName}>
                  Credit limit
                </Label>
                <Input
                  id="credit-card-limit"
                  value={creditLimit}
                  onChange={(e) => {
                    setCreditLimit(e.target.value)
                    setMoneyError(null)
                  }}
                  onInvalid={() => handleMoneyInvalid('Credit limit', creditLimit)}
                  placeholder="e.g. 50000"
                  type="number"
                  min="0"
                  step={moneyStep}
                  inputMode="decimal"
                  autoComplete="off"
                  className={cn(accountFormControlClassName, 'tabular-nums')}
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-statement-day" className={workspaceFormLabelClassName}>
                  Statement day
                </Label>
                <Input
                  id="credit-card-statement-day"
                  type="number"
                  min={1}
                  max={31}
                  value={statementDay}
                  onChange={(e) => setStatementDay(e.target.value)}
                  placeholder="1-31"
                  autoComplete="off"
                  className={accountFormControlClassName}
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label
                  htmlFor="credit-card-payment-due-day"
                  className={workspaceFormLabelClassName}
                >
                  Payment due day
                </Label>
                <Input
                  id="credit-card-payment-due-day"
                  type="number"
                  min={1}
                  max={31}
                  value={paymentDueDay}
                  onChange={(e) => setPaymentDueDay(e.target.value)}
                  placeholder="1-31"
                  autoComplete="off"
                  className={accountFormControlClassName}
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label className={workspaceFormLabelClassName}>Autopay</Label>
                <VestrySearchableSelection
                  id="credit-card-autopay-mode"
                  ariaLabel="Autopay"
                  value={autopayMode}
                  onValueChange={(value) =>
                    setAutopayMode(
                      value as 'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
                    )
                  }
                  options={[...AUTOPAY_MODE_OPTIONS]}
                  placeholder="Autopay mode"
                  searchPlaceholder="Search autopay"
                  emptyText="No autopay mode found"
                  triggerClassName={accountFormSelectTriggerClassName}
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label className={workspaceFormLabelClassName}>Minimum payment rule</Label>
                <Popover open={minPaymentRuleMenuOpen} onOpenChange={setMinPaymentRuleMenuOpen}>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      id="credit-card-minimum-payment-rule"
                      aria-label="Minimum payment rule"
                      aria-expanded={minPaymentRuleMenuOpen}
                      className={cn('flex w-full items-center', accountFormSelectTriggerClassName)}
                    >
                      <span className="min-w-0 flex-1 truncate">
                        {MINIMUM_PAYMENT_RULE_OPTIONS.find(
                          (option) => option.value === minimumPaymentRule
                        )?.label ?? 'Minimum payment rule'}
                      </span>
                      <HugeiconsIcon
                        icon={ArrowDown01Icon}
                        size={13}
                        strokeWidth={1.7}
                        className="shrink-0 text-zinc-400"
                        aria-hidden
                      />
                    </button>
                  </PopoverTrigger>
                  <VestrySelectionMenuContent
                    align="start"
                    side="bottom"
                    sideOffset={6}
                    className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                  >
                    {MINIMUM_PAYMENT_RULE_OPTIONS.map((option) => (
                      <VestrySelectionMenuOption
                        key={option.value}
                        label={option.label}
                        selected={option.value === minimumPaymentRule}
                        onSelect={() => {
                          setMinimumPaymentRule(option.value)
                          setMinPaymentRuleMenuOpen(false)
                        }}
                      />
                    ))}
                  </VestrySelectionMenuContent>
                </Popover>
              </div>
              <div className="flex flex-col gap-2">
                <Label className={workspaceFormLabelClassName}>Default funding account</Label>
                <Popover open={fundingAccountMenuOpen} onOpenChange={setFundingAccountMenuOpen}>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      id="credit-card-default-funding"
                      aria-label="Default funding account"
                      aria-expanded={fundingAccountMenuOpen}
                      className={cn(
                        'flex w-full items-center gap-2',
                        accountFormSelectTriggerClassName
                      )}
                    >
                      {selectedFundingAccount ? (
                        <AccountNetworkMark
                          account={selectedFundingAccount}
                          iconSize={15}
                          className="size-4"
                        />
                      ) : (
                        <HugeiconsIcon
                          icon={WalletCardsIcon}
                          size={15}
                          strokeWidth={1.7}
                          className="shrink-0 text-zinc-400"
                          aria-hidden
                        />
                      )}
                      <span className="min-w-0 flex-1 truncate">
                        {selectedFundingAccount?.name ?? 'No default'}
                      </span>
                      <HugeiconsIcon
                        icon={ArrowDown01Icon}
                        size={13}
                        strokeWidth={1.7}
                        className="shrink-0 text-zinc-400"
                        aria-hidden
                      />
                    </button>
                  </PopoverTrigger>
                  <VestrySelectionMenuContent
                    align="start"
                    side="bottom"
                    sideOffset={6}
                    className="w-[var(--radix-popover-trigger-width)] pt-1 pb-1"
                  >
                    <div className="relative flex max-h-72 flex-col">
                      <div className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide">
                        <VestrySelectionMenuOption
                          className="mx-0 w-full"
                          icon={
                            <HugeiconsIcon
                              icon={WalletCardsIcon}
                              size={15}
                              strokeWidth={1.7}
                              className="text-zinc-300"
                              aria-hidden
                            />
                          }
                          label="No default"
                          selected={defaultFundingAccountId === 'none'}
                          onSelect={() => {
                            setDefaultFundingAccountId('none')
                            setFundingAccountMenuOpen(false)
                          }}
                        />
                        {fundingAccounts.map((candidate) => (
                          <AccountVestrySelectionOption
                            key={candidate.id}
                            account={candidate}
                            className="mx-0 w-full"
                            selected={candidate.id === defaultFundingAccountId}
                            onSelect={() => {
                              setDefaultFundingAccountId(candidate.id)
                              setFundingAccountMenuOpen(false)
                            }}
                          />
                        ))}
                      </div>
                    </div>
                  </VestrySelectionMenuContent>
                </Popover>
              </div>
              {minimumPaymentRule === 'fixed_amount' ? (
                <div className="flex flex-col gap-2 sm:col-span-2">
                  <Label
                    htmlFor="credit-card-minimum-payment-fixed-amount"
                    className={workspaceFormLabelClassName}
                  >
                    Fixed minimum payment amount
                  </Label>
                  <Input
                    id="credit-card-minimum-payment-fixed-amount"
                    value={minimumPaymentFixedAmount}
                    onChange={(e) => {
                      setMinimumPaymentFixedAmount(e.target.value)
                      setMoneyError(null)
                    }}
                    onInvalid={() =>
                      handleMoneyInvalid('Fixed minimum payment amount', minimumPaymentFixedAmount)
                    }
                    placeholder="e.g. 500"
                    type="number"
                    min={moneyStep}
                    step={moneyStep}
                    inputMode="decimal"
                    required={minimumPaymentRule === 'fixed_amount'}
                    autoComplete="off"
                    className={cn(accountFormControlClassName, 'tabular-nums')}
                  />
                </div>
              ) : null}

              {!account ? (
                <div className="flex flex-col gap-2 sm:col-span-2">
                  <h4 className="text-sm font-medium text-zinc-950">Previous statement</h4>
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div className="flex flex-col gap-2">
                      <Label
                        htmlFor="credit-card-seed-balance"
                        className={workspaceFormLabelClassName}
                      >
                        Statement balance
                      </Label>
                      <Input
                        id="credit-card-seed-balance"
                        value={seedStatementBalance}
                        onChange={(event) => {
                          setSeedStatementBalance(event.target.value)
                          setMoneyError(null)
                        }}
                        onInvalid={() =>
                          handleMoneyInvalid('Statement balance', seedStatementBalance)
                        }
                        type="number"
                        min="0"
                        step={moneyStep}
                        inputMode="decimal"
                        placeholder="e.g. 2000"
                        autoComplete="off"
                        className={cn(accountFormControlClassName, 'tabular-nums')}
                      />
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label
                        htmlFor="credit-card-seed-minimum"
                        className={workspaceFormLabelClassName}
                      >
                        Minimum due
                      </Label>
                      <Input
                        id="credit-card-seed-minimum"
                        value={seedMinimumDue}
                        onChange={(event) => {
                          setSeedMinimumDue(event.target.value)
                          setMoneyError(null)
                        }}
                        onInvalid={() => handleMoneyInvalid('Minimum due', seedMinimumDue)}
                        type="number"
                        min="0"
                        step={moneyStep}
                        inputMode="decimal"
                        placeholder="e.g. 500"
                        autoComplete="off"
                        className={cn(accountFormControlClassName, 'tabular-nums')}
                      />
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label
                        htmlFor="credit-card-seed-closing"
                        className={workspaceFormLabelClassName}
                      >
                        Closing date
                      </Label>
                      <Input
                        id="credit-card-seed-closing"
                        type="date"
                        value={seedClosingDate}
                        onChange={(event) => setSeedClosingDate(event.target.value)}
                        placeholder="YYYY-MM-DD"
                        autoComplete="off"
                        className={accountFormControlClassName}
                      />
                    </div>
                    <div className="flex flex-col gap-2">
                      <Label htmlFor="credit-card-seed-due" className={workspaceFormLabelClassName}>
                        Due date
                      </Label>
                      <Input
                        id="credit-card-seed-due"
                        type="date"
                        value={seedDueDate}
                        onChange={(event) => setSeedDueDate(event.target.value)}
                        min={seedClosingDate || undefined}
                        autoComplete="off"
                        className={accountFormControlClassName}
                      />
                    </div>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}

        {!account && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <Label htmlFor={openingBalanceInputId} className={workspaceFormLabelClassName}>
                {accountType === 'credit_card' || accountType === 'liability'
                  ? 'Current amount owed'
                  : 'Opening balance'}
              </Label>
              <Input
                id={openingBalanceInputId}
                value={openingBalance}
                onChange={(e) => {
                  setOpeningBalance(e.target.value)
                  setMoneyError(null)
                }}
                onInvalid={() => handleMoneyInvalid('Opening balance', openingBalance)}
                placeholder={moneyPlaceholder}
                type="number"
                step={moneyStep}
                className={cn(accountFormControlClassName, 'tabular-nums')}
                inputMode="decimal"
                autoComplete="off"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor={openingBalanceAsOfInputId} className={workspaceFormLabelClassName}>
                Balance as of
              </Label>
              <Input
                id={openingBalanceAsOfInputId}
                type="date"
                value={openingBalanceAsOf}
                max={getLocalDateKey(new Date(), timezone)}
                onChange={(event) => setOpeningBalanceAsOf(event.target.value)}
                required
                className={accountFormControlClassName}
              />
            </div>
          </div>
        )}

        {moneyError ? (
          <p role="alert" className="text-sm text-destructive">
            {moneyError}
          </p>
        ) : null}

        <div className="flex items-center gap-2">
          <Checkbox
            id={includeNetWorthId}
            checked={includeNetWorth}
            onCheckedChange={(v) => setIncludeNetWorth(v === true)}
          />
          <Label
            htmlFor={includeNetWorthId}
            className="cursor-pointer font-normal text-sm text-zinc-600"
          >
            Include in net worth calculation
          </Label>
        </div>

        <div className="flex flex-col gap-2">
          <Label htmlFor={notesInputId} className={workspaceFormLabelClassName}>
            Notes <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Textarea
            id={notesInputId}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Account details, numbers, or purpose..."
            rows={2}
            className={cn(
              accountFormControlClassName,
              'h-auto min-h-[64px] resize-none py-2 leading-normal hover:bg-white'
            )}
          />
        </div>
      </div>

      <DialogFooter className={workspaceAccountFormStyles.footer}>
        <Button type="button" variant="outline" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" size="sm">
          Save account
        </Button>
      </DialogFooter>
    </form>
  )
}
