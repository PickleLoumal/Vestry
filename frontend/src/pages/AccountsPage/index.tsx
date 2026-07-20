import { AccountsRoster } from '@/components/accounts/AccountsRoster'
import { AccountsSummaryKpiRow } from '@/components/accounts/AccountsSummaryKpiRow'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CategoryMatrixDrilldown } from '@/components/accounts/CategoryMatrixDrilldown'
import {
  CategoryMatrixTable,
  type SelectedMatrixCell,
} from '@/components/accounts/CategoryMatrixTable'
import { useCategoryMatrix, useQuantDeepscan } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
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
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import {
  WORKSPACE_FORM_OVERLAY_CLASS,
  workspaceFormControlClassName,
  workspaceFormLabelClassName,
} from '@/components/ui/workspace-form-dialog'
import { getLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import {
  useCreateAccountAccountsPost,
  useCreateLedgerLedgersPost,
  useListAccountsAccountsGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api'
import type { AccountCreateRequest, AccountResponse, AccountUpdateRequest } from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import {
  currencyAmountInputToWire,
  currencyInputStep,
  currencyMinorUnits,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { Database01Icon, PlusSignIcon, WalletCardsIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useState } from 'react'

import { normalizeOpeningBalanceForAccountType } from './accountSemantics'

/** Months of cash-flow history requested for the deepscan KPIs (API max 60). */
const ACCOUNTS_TRAJECTORY_CASHFLOW_MONTHS = 60
/** Months of history requested for the category x month matrix. */
const ACCOUNTS_MATRIX_MONTHS = 12

const CURRENCIES = currencyCodes as string[]
type AccountSubtype =
  | 'checking'
  | 'savings'
  | 'cash'
  | 'e_wallet'
  | 'credit_card'
  | 'loan'
  | 'line_of_credit'

const ACCOUNT_TYPE_OPTIONS = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liabilities' },
] as const

const ACCOUNT_SUBTYPE_OPTIONS: Record<string, Array<{ value: AccountSubtype; label: string }>> = {
  asset: [
    { value: 'checking', label: 'Checking' },
    { value: 'savings', label: 'Savings' },
    { value: 'cash', label: 'Cash' },
    { value: 'e_wallet', label: 'E-wallet' },
  ],
  liability: [
    { value: 'credit_card', label: 'Credit card' },
    { value: 'loan', label: 'Loan' },
    { value: 'line_of_credit', label: 'Line of credit' },
  ],
}

const AUTOPAY_MODE_OPTIONS = [
  { value: 'off', label: 'Off' },
  { value: 'minimum_due', label: 'Minimum due' },
  { value: 'statement_balance', label: 'Statement balance' },
  { value: 'full_balance', label: 'Full balance' },
] as const

const MINIMUM_PAYMENT_RULE_OPTIONS = [
  { value: 'issuer_default', label: 'Full statement balance fallback' },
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

// Backend already accepts these fields; generated types stay narrow until manual codegen runs.
type AccountCreatePayload = AccountCreateRequest & {
  credit_card?: CreditCardProfilePayload | null
  seed_statement?: SeedStatementPayload | null
}
type AccountUpdatePayload = AccountUpdateRequest & {
  credit_card?: CreditCardProfilePayload | null
}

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
  const queryClient = useQueryClient()
  const [accountModal, setAccountModal] = useState<'create' | AccountResponse | null>(null)
  const [selectedCell, setSelectedCell] = useState<SelectedMatrixCell | null>(null)

  const {
    currency: reportingCurrency,
    ledger: canonicalLedger,
    isLoading: reportingCurrencyLoading,
  } = useReportingCurrency()

  const { data: accountsRes } = useListAccountsAccountsGet()
  const accounts: AccountResponse[] =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []

  const { data: quantReport } = useQuantDeepscan({
    cashFlowMonths: ACCOUNTS_TRAJECTORY_CASHFLOW_MONTHS,
  })

  const {
    data: matrixReport,
    isLoading: matrixLoading,
    isError: matrixError,
  } = useCategoryMatrix({ months: ACCOUNTS_MATRIX_MONTHS })

  const createLedger = useCreateLedgerLedgersPost()
  const createAccount = useCreateAccountAccountsPost()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()

  const handleInitializeSystem = async () => {
    try {
      await createLedger.mutateAsync({
        data: { name: 'My Ledger' },
      })
      queryClient.invalidateQueries({ queryKey: ['/ledgers'] })
    } catch (error) {
      alert(getErrorMessage(error))
    }
  }

  const dialogOpen = accountModal !== null && canonicalLedger !== null

  /** Hero band model — derived from accounts + Quant deepscan totals. */
  const heroModel = useMemo(() => {
    if (!reportingCurrency) return null
    const moneyAccounts = accounts.filter((a) => a.type === 'asset' || a.type === 'liability')
    const mixedCurrency = moneyAccounts.some((a) => a.currency_code !== reportingCurrency)
    const includedMoneyAccounts = moneyAccounts.filter((a) => a.include_net_worth).length
    return {
      reportingCurrency,
      mixedCurrency,
      includedMoneyAccounts,
    }
  }, [accounts, reportingCurrency])

  const netWorth = quantReport?.metrics?.net_worth
  const liquidAssets = netWorth?.financial_structure?.liquid_assets ?? null
  const totalLiabilities =
    typeof netWorth?.total_liabilities === 'number' ? netWorth.total_liabilities : null
  const totalAssets = typeof netWorth?.total_assets === 'number' ? netWorth.total_assets : null
  const momChange = typeof netWorth?.mom_change === 'number' ? netWorth.mom_change : null
  const assetAccountCount = accounts.filter((a) => a.type === 'asset').length
  const liabilityAccountCount = accounts.filter((a) => a.type === 'liability').length

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Accounts' }]}
        actions={
          !reportingCurrencyLoading && !canonicalLedger ? (
            <Button type="button" size="sm" onClick={handleInitializeSystem}>
              <HugeiconsIcon icon={Database01Icon} size={14} strokeWidth={1.7} aria-hidden />
              Initialize system
            </Button>
          ) : (
            <Button type="button" size="sm" onClick={() => setAccountModal('create')}>
              <HugeiconsIcon icon={PlusSignIcon} size={14} strokeWidth={1.8} aria-hidden />
              New account
            </Button>
          )
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 select-none [&_input]:select-text [&_textarea]:select-text"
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
                  Initialize the ledger before creating accounts.
                </p>
              </div>
              <button
                type="button"
                onClick={handleInitializeSystem}
                className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
              >
                <HugeiconsIcon
                  icon={Database01Icon}
                  size={14}
                  strokeWidth={1.7}
                  className="shrink-0 text-zinc-500"
                  aria-hidden
                />
                Initialize system
              </button>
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
          ) : (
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
                momChange={momChange}
              />

              <section aria-label="Accounts" className="flex min-w-0 flex-col gap-6">
                <AccountsRoster
                  accounts={accounts}
                  reportingCurrency={heroModel.reportingCurrency}
                />
              </section>

              <section aria-label="Cash flow matrix" className="min-w-0">
                <CategoryMatrixTable
                  data={matrixReport}
                  reportingCurrency={reportingCurrency}
                  isLoading={matrixLoading}
                  isError={matrixError}
                  selectedCell={
                    selectedCell
                      ? { categoryId: selectedCell.categoryId, period: selectedCell.period }
                      : null
                  }
                  onSelectCell={setSelectedCell}
                />
              </section>

              <CategoryMatrixDrilldown
                selected={selectedCell}
                reportingCurrency={reportingCurrency}
                onClose={() => setSelectedCell(null)}
              />
            </>
          )}
        </main>
      </div>

      <Dialog
        open={dialogOpen}
        onOpenChange={(open) => {
          if (!open) setAccountModal(null)
        }}
      >
        <DialogContent
          showClose={false}
          className="flex max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] max-w-[640px] flex-col gap-0 overflow-hidden p-0"
          overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
        >
          <DialogHeader className="shrink-0 space-y-1.5 border-b border-zinc-100 px-5 py-4 pr-14 text-left sm:px-6">
            <DialogTitle className="text-base font-medium leading-none tracking-normal text-zinc-950">
              {accountModal === 'create' ? 'New account' : 'Edit account'}
            </DialogTitle>
            <DialogDescription className="text-[13px] leading-5 text-zinc-500">
              {accountModal === 'create'
                ? 'Add an account to your ledger. Values apply on save.'
                : 'Update account metadata. Balance is not changed here.'}
            </DialogDescription>
            <DialogClose asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Close"
                className="absolute right-4 top-3.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900"
              >
                <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
              </Button>
            </DialogClose>
          </DialogHeader>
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
                      subtype: data.subtype,
                      currency_code: data.currencyCode,
                      opening_balance: data.openingBalance,
                      opening_balance_as_of: data.openingBalanceAsOf,
                      include_net_worth: data.includeNetWorth,
                      notes: data.notes,
                      card_network: data.cardNetwork,
                      card_last4: data.cardLast4,
                      credit_card:
                        data.subtype === 'credit_card' ? (data.creditCard ?? null) : null,
                      seed_statement:
                        data.subtype === 'credit_card' ? (data.seedStatement ?? null) : null,
                    }
                    await createAccount.mutateAsync({
                      data: createPayload,
                    })
                  } else {
                    const updatePayload: AccountUpdatePayload = {
                      name: data.name,
                      account_role: data.accountType,
                      subtype: data.subtype,
                      currency_code: data.currencyCode,
                      include_net_worth: data.includeNetWorth,
                      notes: data.notes,
                      card_network: data.cardNetwork,
                      card_last4: data.cardLast4,
                      credit_card:
                        data.subtype === 'credit_card' ? (data.creditCard ?? null) : null,
                    }
                    await updateAccount.mutateAsync({
                      accountId: accountModal.id,
                      data: updatePayload,
                    })
                  }
                  queryClient.invalidateQueries({ queryKey: ['/accounts/'] })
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
  { value: 'generic', label: 'None / other' },
  { value: 'visa', label: 'Visa' },
  { value: 'mastercard', label: 'Mastercard' },
  { value: 'unionpay', label: 'UnionPay / 银联' },
] as const

type CardNetworkOption = (typeof CARD_NETWORK_OPTIONS)[number]['value']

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
    accountType: string
    currencyCode: string
    openingBalance?: number
    openingBalanceAsOf?: string
    includeNetWorth?: boolean
    notes?: string
    subtype?: AccountSubtype | null
    cardNetwork: CardNetworkOption
    cardLast4?: string | null
    creditCard?: CreditCardProfilePayload
    seedStatement?: SeedStatementPayload
  }) => void
  onCancel: () => void
}) {
  const { currency: reportingCurrency } = useReportingCurrency()
  const timezone = useProfileTimezone()
  const [name, setName] = useState(account?.name ?? '')
  const [accountType, setAccountType] = useState(account?.type ?? 'asset')
  const [subtype, setSubtype] = useState<AccountSubtype | 'none'>(
    (account?.subtype as AccountSubtype | undefined) ?? 'none'
  )
  const [cardNetwork, setCardNetwork] = useState<CardNetworkOption>(
    account?.card_network ?? 'generic'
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
  const [notes, setNotes] = useState(account?.notes ?? '')
  const [issuer, setIssuer] = useState(account?.credit_card?.issuer ?? '')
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
  const [gracePeriodDays, setGracePeriodDays] = useState(
    account?.credit_card?.grace_period_days != null
      ? String(account.credit_card.grace_period_days)
      : ''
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
  const nameInputId = useId()
  const openingBalanceInputId = useId()
  const openingBalanceAsOfInputId = useId()
  const notesInputId = useId()
  const includeNetWorthId = useId()
  const subtypeOptions = ACCOUNT_SUBTYPE_OPTIONS[accountType] ?? []
  const isCreditCard = subtype === 'credit_card'
  const showCardBrandSelector = accountType === 'asset' || accountType === 'liability'
  const fundingAccounts = accounts.filter((candidate) => candidate.type === 'asset')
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

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        setMoneyError(null)
        const normalizedSubtype = subtype === 'none' ? null : subtype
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
        const shouldCreateSeedStatement =
          !account && normalizedSubtype === 'credit_card' && hasAnySeedField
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
        const creditCardPayload =
          normalizedSubtype === 'credit_card'
            ? {
                issuer: issuer.trim() || undefined,
                credit_limit: parsedCreditLimit,
                statement_day: parseOptionalNumber(statementDay),
                payment_due_day: parseOptionalNumber(paymentDueDay),
                grace_period_days: parseOptionalNumber(gracePeriodDays),
                autopay_mode: autopayMode,
                minimum_payment_rule: minimumPaymentRule,
                minimum_payment_fixed_amount: parsedMinimumPaymentFixedAmount,
                default_funding_account_id:
                  defaultFundingAccountId === 'none' ? undefined : defaultFundingAccountId,
              }
            : undefined
        const seedStatementPayload =
          !account &&
          normalizedSubtype === 'credit_card' &&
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
          subtype: normalizedSubtype,
          currencyCode,
          openingBalance: normalizeOpeningBalanceForAccountType(
            accountType,
            parsedOpeningBalance ?? 0
          ),
          openingBalanceAsOf: !account ? openingBalanceAsOf : undefined,
          includeNetWorth,
          notes: notes || undefined,
          cardNetwork,
          cardLast4: normalizedCardLast4,
          creditCard: creditCardPayload,
          seedStatement: seedStatementPayload,
        })
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-5 sm:px-6">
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
              className={workspaceFormControlClassName}
            />
          </div>

          <div className="flex flex-col gap-2">
            <Label htmlFor="account-type-select" className={workspaceFormLabelClassName}>
              Type
            </Label>
            <Select
              value={accountType}
              onValueChange={(nextType) => {
                setAccountType(nextType)
                const allowedSubtypes = ACCOUNT_SUBTYPE_OPTIONS[nextType] ?? []
                if (!allowedSubtypes.some((option) => option.value === subtype)) {
                  setSubtype('none')
                }
              }}
            >
              <SelectTrigger
                id="account-type-select"
                className={`w-full ${workspaceFormControlClassName}`}
              >
                <SelectValue placeholder="Select type" />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {ACCOUNT_TYPE_OPTIONS.map(({ value, label }) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>

          <div className="flex flex-col gap-2">
            <Label htmlFor="currency-select">Currency</Label>
            <Select
              value={currencyCode}
              onValueChange={(nextCurrency) => {
                setCurrencyCode(nextCurrency)
                setMoneyError(null)
              }}
            >
              <SelectTrigger id="currency-select" className="w-full">
                <SelectValue placeholder="Select currency" />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {CURRENCIES.map((c) => (
                    <SelectItem key={c} value={c}>
                      {c}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>

          {subtypeOptions.length > 0 ? (
            <div className="flex flex-col gap-2 sm:col-span-2">
              <Label htmlFor="account-subtype-select">Subtype</Label>
              <Select
                value={subtype}
                onValueChange={(value) => setSubtype(value as AccountSubtype | 'none')}
              >
                <SelectTrigger id="account-subtype-select" className="w-full">
                  <SelectValue placeholder="Select subtype" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="none">None</SelectItem>
                    {subtypeOptions.map(({ value, label }) => (
                      <SelectItem key={value} value={value}>
                        {label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
          ) : null}

          {showCardBrandSelector ? (
            <>
              <div className="flex flex-col gap-2">
                <Label htmlFor="card-network-select">Card brand</Label>
                <Select
                  value={cardNetwork}
                  onValueChange={(v) => setCardNetwork(v as CardNetworkOption)}
                >
                  <SelectTrigger id="card-network-select" className="w-full">
                    <SelectValue placeholder="Card network" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {CARD_NETWORK_OPTIONS.map(({ value, label }) => (
                        <SelectItem key={value} value={value}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="card-last4-input">Last 4 digits</Label>
                <Input
                  id="card-last4-input"
                  value={cardLast4}
                  onChange={(event) =>
                    setCardLast4(event.target.value.replace(/\D/g, '').slice(0, 4))
                  }
                  placeholder="1234"
                  inputMode="numeric"
                  maxLength={4}
                  autoComplete="off"
                />
              </div>
            </>
          ) : null}
        </div>

        {isCreditCard ? (
          <div className="flex flex-col gap-5">
            <Separator className="bg-zinc-100" />

            <div>
              <h3 className="text-sm font-medium text-zinc-950">Credit card profile</h3>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-issuer">Issuer</Label>
                <Input
                  id="credit-card-issuer"
                  value={issuer}
                  onChange={(e) => setIssuer(e.target.value)}
                  placeholder="e.g. HSBC"
                  autoComplete="off"
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-limit">Credit limit</Label>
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
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-statement-day">Statement day</Label>
                <Input
                  id="credit-card-statement-day"
                  type="number"
                  min={1}
                  max={31}
                  value={statementDay}
                  onChange={(e) => setStatementDay(e.target.value)}
                  placeholder="1-31"
                  autoComplete="off"
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-payment-due-day">Payment due day</Label>
                <Input
                  id="credit-card-payment-due-day"
                  type="number"
                  min={1}
                  max={31}
                  value={paymentDueDay}
                  onChange={(e) => setPaymentDueDay(e.target.value)}
                  placeholder="1-31"
                  autoComplete="off"
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-grace-days">Grace period (days)</Label>
                <Input
                  id="credit-card-grace-days"
                  value={gracePeriodDays}
                  onChange={(e) => setGracePeriodDays(e.target.value)}
                  placeholder="e.g. 25"
                  inputMode="numeric"
                  autoComplete="off"
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="credit-card-autopay-mode">Autopay</Label>
                <Select
                  value={autopayMode}
                  onValueChange={(value) =>
                    setAutopayMode(
                      value as 'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
                    )
                  }
                >
                  <SelectTrigger id="credit-card-autopay-mode" className="w-full">
                    <SelectValue placeholder="Autopay mode" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {AUTOPAY_MODE_OPTIONS.map(({ value, label }) => (
                        <SelectItem key={value} value={value}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </div>
              <div className="flex flex-col gap-2 sm:col-span-2">
                <Label htmlFor="credit-card-minimum-payment-rule">Minimum payment rule</Label>
                <Select
                  value={minimumPaymentRule}
                  onValueChange={(value) => setMinimumPaymentRule(value as MinimumPaymentRule)}
                >
                  <SelectTrigger id="credit-card-minimum-payment-rule" className="w-full">
                    <SelectValue placeholder="Minimum payment rule" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {MINIMUM_PAYMENT_RULE_OPTIONS.map(({ value, label }) => (
                        <SelectItem key={value} value={value}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </div>
              {minimumPaymentRule === 'fixed_amount' ? (
                <div className="flex flex-col gap-2 sm:col-span-2">
                  <Label htmlFor="credit-card-minimum-payment-fixed-amount">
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
                  />
                </div>
              ) : null}
              <div className="flex flex-col gap-2 sm:col-span-2">
                <Label htmlFor="credit-card-default-funding">Default funding account</Label>
                <Select value={defaultFundingAccountId} onValueChange={setDefaultFundingAccountId}>
                  <SelectTrigger id="credit-card-default-funding" className="w-full">
                    <SelectValue placeholder="Select funding account" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      <SelectItem value="none">No default</SelectItem>
                      {fundingAccounts.map((candidate) => (
                        <SelectItem key={candidate.id} value={candidate.id}>
                          {candidate.name} · {candidate.currency_code}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </div>

              {!account ? (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 sm:col-span-2">
                  <div className="sm:col-span-2">
                    <Separator className="bg-zinc-100 my-2" />
                    <h4 className="mt-2 text-sm font-medium text-zinc-950">Previous statement</h4>
                  </div>
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="credit-card-seed-balance">Statement balance</Label>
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
                    />
                  </div>
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="credit-card-seed-minimum">Minimum due</Label>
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
                    />
                  </div>
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="credit-card-seed-closing">Closing date</Label>
                    <Input
                      id="credit-card-seed-closing"
                      type="date"
                      value={seedClosingDate}
                      onChange={(event) => setSeedClosingDate(event.target.value)}
                      placeholder="YYYY-MM-DD"
                      autoComplete="off"
                    />
                  </div>
                  <div className="flex flex-col gap-2">
                    <Label htmlFor="credit-card-seed-due">Due date</Label>
                    <Input
                      id="credit-card-seed-due"
                      type="date"
                      value={seedDueDate}
                      onChange={(event) => setSeedDueDate(event.target.value)}
                      min={seedClosingDate || undefined}
                      autoComplete="off"
                    />
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}

        <Separator className="bg-zinc-100" />

        {!account && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <Label htmlFor={openingBalanceInputId}>
                {accountType === 'liability' ? 'Current amount owed' : 'Opening balance'}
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
                className="font-mono tabular-nums"
                inputMode="decimal"
                autoComplete="off"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor={openingBalanceAsOfInputId}>Balance as of</Label>
              <Input
                id={openingBalanceAsOfInputId}
                type="date"
                value={openingBalanceAsOf}
                max={getLocalDateKey(new Date(), timezone)}
                onChange={(event) => setOpeningBalanceAsOf(event.target.value)}
                required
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
          <Label htmlFor={notesInputId}>
            Notes <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Textarea
            id={notesInputId}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Account details, numbers, or purpose..."
            rows={2}
            className="resize-none"
          />
        </div>
      </div>

      <DialogFooter className="shrink-0 flex-row items-center justify-end gap-2 border-t border-zinc-100 px-5 py-4 sm:space-x-0 sm:px-6">
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit">Save account</Button>
      </DialogFooter>
    </form>
  )
}
