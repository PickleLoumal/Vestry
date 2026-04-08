import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { AccountsOverviewSection } from '@/components/accounts/AccountsOverviewSection'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
import { MonthlyDayPickerField } from '@/components/accounts/MonthlyDayPickerField'
import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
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
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { FieldDescription } from '@/components/ui/field'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import {
  useCreateAccountAccountsPost,
  useCreateLedgerLedgersPost,
  useListAccountsAccountsGet,
  useListLedgersLedgersGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api'
import type { AccountResponse, LedgerResponse } from '@/shared/api'
import {
  ArrowDownIcon,
  ArrowUpIcon,
  CardStackIcon,
  ChevronRightIcon,
  LayersIcon,
  PlusIcon,
  TokensIcon,
} from '@radix-ui/react-icons'
import { useQueryClient } from '@tanstack/react-query'
import { useId, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

const CURRENCIES = ['HKD', 'USD', 'CNY', 'JPY', 'EUR', 'GBP'] as const
type AccountSubtype = 'checking' | 'savings' | 'cash' | 'credit_card' | 'loan' | 'line_of_credit'

const ACCOUNT_TYPES = [
  {
    value: 'asset',
    label: 'Assets',
    icon: LayersIcon,
    color: 'text-emerald-600',
    bg: 'bg-emerald-50',
  },
  {
    value: 'liability',
    label: 'Liabilities',
    icon: CardStackIcon,
    color: 'text-rose-600',
    bg: 'bg-rose-50',
  },
  {
    value: 'income',
    label: 'Income',
    icon: ArrowDownIcon,
    color: 'text-blue-600',
    bg: 'bg-blue-50',
  },
  {
    value: 'expense',
    label: 'Expenses',
    icon: ArrowUpIcon,
    color: 'text-orange-600',
    bg: 'bg-orange-50',
  },
] as const
const ACCOUNT_SUBTYPE_OPTIONS: Record<string, Array<{ value: AccountSubtype; label: string }>> = {
  asset: [
    { value: 'checking', label: 'Checking' },
    { value: 'savings', label: 'Savings' },
    { value: 'cash', label: 'Cash' },
  ],
  liability: [
    { value: 'credit_card', label: 'Credit card' },
    { value: 'loan', label: 'Loan' },
    { value: 'line_of_credit', label: 'Line of credit' },
  ],
  income: [],
  expense: [],
}
const AUTOPAY_MODE_OPTIONS = [
  { value: 'off', label: 'Off' },
  { value: 'minimum_due', label: 'Minimum due' },
  { value: 'statement_balance', label: 'Statement balance' },
  { value: 'full_balance', label: 'Full balance' },
] as const
const MINIMUM_PAYMENT_RULE_OPTIONS = [
  { value: 'issuer_default', label: 'Issuer default' },
  { value: 'fixed_amount', label: 'Fixed amount' },
  { value: 'percentage_of_balance', label: 'Percentage of balance' },
] as const

function getLedgerCreatedAtMs(createdAt: string | null | undefined): number {
  const timestamp = Date.parse(createdAt ?? '')
  return Number.isNaN(timestamp) ? Number.POSITIVE_INFINITY : timestamp
}

function getCanonicalLedger(ledgers: LedgerResponse[]): LedgerResponse | null {
  return ledgers.reduce<LedgerResponse | null>((canonical, ledger) => {
    if (canonical === null) return ledger
    return getLedgerCreatedAtMs(ledger.created_at) < getLedgerCreatedAtMs(canonical.created_at)
      ? ledger
      : canonical
  }, null)
}

function getErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) {
    return error.message
  }
  return 'Request failed, please try again'
}

function formatMoney(amount: number, currencyCode: string): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: currencyCode,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount)
}

function parseOptionalNumber(value: string): number | undefined {
  if (!value.trim()) return undefined
  const parsed = Number.parseFloat(value)
  return Number.isFinite(parsed) ? parsed : undefined
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: account workspace is already stateful and will be decomposed separately from this credit-card change.
export function AccountsPage() {
  const queryClient = useQueryClient()
  const [accountModal, setAccountModal] = useState<'create' | AccountResponse | null>(null)

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []
  const canonicalLedger = getCanonicalLedger(ledgers)

  const { data: accountsRes } = useListAccountsAccountsGet()
  const accounts: AccountResponse[] =
    accountsRes && 'data' in accountsRes && Array.isArray(accountsRes.data) ? accountsRes.data : []

  const createLedger = useCreateLedgerLedgersPost()
  const createAccount = useCreateAccountAccountsPost()
  const updateAccount = useUpdateAccountAccountsAccountIdPut()

  const handleInitializeSystem = async () => {
    try {
      await createLedger.mutateAsync({
        data: { name: 'My Ledger', base_currency: 'HKD' },
      })
      queryClient.invalidateQueries({ queryKey: ['/ledgers'] })
    } catch (error) {
      alert(getErrorMessage(error))
    }
  }

  const dialogOpen = accountModal !== null && canonicalLedger !== null
  const groupedAccounts = useMemo(() => {
    const groups = {
      asset: [] as AccountResponse[],
      liability: [] as AccountResponse[],
      income: [] as AccountResponse[],
      expense: [] as AccountResponse[],
    }
    for (const acc of accounts) {
      if (groups[acc.type as keyof typeof groups]) {
        groups[acc.type as keyof typeof groups].push(acc)
      }
    }
    for (const key of Object.keys(groups)) {
      groups[key as keyof typeof groups].sort((a, b) => a.name.localeCompare(b.name))
    }
    return groups
  }, [accounts])

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Accounts' }]}
        actions={
          !canonicalLedger ? (
            <Button type="button" size="sm" onClick={handleInitializeSystem}>
              <TokensIcon className="mr-1.5 size-4" aria-hidden />
              Initialize System
            </Button>
          ) : (
            <Button type="button" size="sm" onClick={() => setAccountModal('create')}>
              <PlusIcon className="mr-1.5 size-4" aria-hidden /> New Account
            </Button>
          )
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main className="p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text">
          {!canonicalLedger ? (
            <Card className="border-dashed">
              <CardContent className="flex flex-col items-center p-12 text-center">
                <TokensIcon className="mb-4 size-8 text-muted-foreground" aria-hidden />
                <h3 className="mb-1 text-sm font-medium">System Not Initialized</h3>
                <p className="text-sm text-muted-foreground">
                  Please initialize the system to start creating accounts.
                </p>
              </CardContent>
            </Card>
          ) : accounts.length === 0 ? (
            <Card className="border-dashed">
              <CardContent className="flex flex-col items-center gap-3 p-12 text-center">
                <CardStackIcon className="size-8 text-muted-foreground" aria-hidden />
                <div className="space-y-1">
                  <h3 className="text-sm font-medium">No Accounts Yet</h3>
                  <p className="text-sm text-muted-foreground">
                    Create your first account to start building the overview.
                  </p>
                </div>
              </CardContent>
            </Card>
          ) : (
            <div className="flex flex-col gap-6">
              <AccountsOverviewSection ledger={canonicalLedger} accounts={accounts} />

              <div className="flex flex-col gap-8 mt-4">
                {(['asset', 'liability', 'income', 'expense'] as const).map((type) => {
                  const group = groupedAccounts[type]
                  if (group.length === 0) return null
                  const config = ACCOUNT_TYPES.find((t) => t.value === type) ?? ACCOUNT_TYPES[0]
                  const Icon = config.icon

                  return (
                    <div key={type} className="flex flex-col gap-3">
                      <div className="flex items-center gap-2 px-1">
                        <Icon className="size-4 shrink-0 text-zinc-500" aria-hidden />
                        <h3 className="text-sm font-medium text-zinc-900">{config.label}</h3>
                        <span className="text-xs text-zinc-400 tabular-nums">{group.length}</span>
                      </div>
                      <div className="flex flex-col rounded-xl border border-zinc-200 bg-white overflow-hidden shadow-sm">
                        {/* biome-ignore lint/complexity/noExcessiveCognitiveComplexity: keep account-row rendering inline until the page is split into smaller presentation components. */}
                        {group.map((account, i) => {
                          const network = resolveCardNetwork(account.card_network, account.name)
                          const isVisa = network === 'visa'
                          const isMC = network === 'mastercard'
                          const isCreditCard = account.subtype === 'credit_card'
                          const creditLimit = account.credit_card?.credit_limit
                          const utilizationPct = account.credit_card?.utilization_pct

                          return (
                            <Link
                              key={account.id}
                              to={`/accounts/${account.id}`}
                              className={cn(
                                'flex items-center justify-between p-4 hover:bg-zinc-50 transition-colors',
                                i !== group.length - 1 && 'border-b border-zinc-100'
                              )}
                            >
                              <div className="flex items-center gap-4">
                                <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-zinc-100 border border-zinc-200/50">
                                  {isVisa ? (
                                    <img src={visaLogoUrl} alt="Visa" className="w-6 opacity-90" />
                                  ) : isMC ? (
                                    <img
                                      src={mastercardSymbolUrl}
                                      alt="Mastercard"
                                      className="w-6 opacity-90"
                                    />
                                  ) : (
                                    <Icon className="size-4 text-zinc-600" />
                                  )}
                                </div>
                                <div className="flex flex-col">
                                  <span className="text-sm font-medium text-zinc-900">
                                    {account.name}
                                  </span>
                                  <div className="flex items-center gap-2 text-xs text-zinc-500">
                                    <span>{account.currency_code}</span>
                                    {account.subtype ? (
                                      <>
                                        <span className="text-zinc-300">•</span>
                                        <span>{account.subtype.replaceAll('_', ' ')}</span>
                                      </>
                                    ) : null}
                                    {isCreditCard && typeof creditLimit === 'number' ? (
                                      <>
                                        <span className="text-zinc-300">•</span>
                                        <span>
                                          Limit {formatMoney(creditLimit, account.currency_code)}
                                        </span>
                                      </>
                                    ) : null}
                                    {isCreditCard && typeof utilizationPct === 'number' ? (
                                      <>
                                        <span className="text-zinc-300">•</span>
                                        <span>{utilizationPct.toFixed(0)}% used</span>
                                      </>
                                    ) : null}
                                    {!account.include_net_worth && (
                                      <>
                                        <span className="text-zinc-300">•</span>
                                        <span>Excluded</span>
                                      </>
                                    )}
                                  </div>
                                </div>
                              </div>
                              <div className="flex items-center gap-4">
                                <span className="text-sm font-medium tabular-nums text-zinc-900">
                                  {formatMoney(account.current_balance, account.currency_code)}
                                </span>
                                <ChevronRightIcon
                                  className="size-4 shrink-0 text-zinc-400"
                                  aria-hidden
                                />
                              </div>
                            </Link>
                          )
                        })}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </main>
      </div>

      <Dialog
        open={dialogOpen}
        onOpenChange={(open) => {
          if (!open) setAccountModal(null)
        }}
      >
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle>{accountModal === 'create' ? 'New Account' : 'Edit Account'}</DialogTitle>
            <DialogDescription>
              {accountModal === 'create'
                ? 'Add an account to your ledger. Values apply on save.'
                : 'Update account metadata. Balance is not changed here.'}
            </DialogDescription>
          </DialogHeader>
          {accountModal && canonicalLedger ? (
            <>
              {/* biome-ignore lint/complexity/noExcessiveCognitiveComplexity: payload assembly is temporarily inline while the account modal still owns create/update branching. */}
              <AccountForm
                key={accountModal === 'create' ? 'create' : accountModal.id}
                account={accountModal === 'create' ? null : accountModal}
                onSubmit={async (data) => {
                  try {
                    if (accountModal === 'create') {
                      await createAccount.mutateAsync({
                        data: {
                          name: data.name,
                          account_type: data.accountType,
                          subtype: data.subtype,
                          currency_code: data.currencyCode,
                          opening_balance: data.openingBalance,
                          include_net_worth: data.includeNetWorth,
                          notes: data.notes,
                          card_network: data.cardNetwork,
                          credit_card:
                            data.subtype === 'credit_card' ? (data.creditCard ?? null) : null,
                        },
                      })
                    } else {
                      await updateAccount.mutateAsync({
                        accountId: accountModal.id,
                        data: {
                          name: data.name,
                          account_role: data.accountType,
                          subtype: data.subtype,
                          currency_code: data.currencyCode,
                          include_net_worth: data.includeNetWorth,
                          notes: data.notes,
                          card_network: data.cardNetwork,
                          credit_card:
                            data.subtype === 'credit_card' ? (data.creditCard ?? null) : null,
                        },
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
            </>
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
] as const

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: the form now owns both generic-account and credit-card profile inputs.
function AccountForm({
  account,
  onSubmit,
  onCancel,
}: {
  account: AccountResponse | null
  onSubmit: (data: {
    name: string
    accountType: string
    currencyCode: string
    openingBalance?: number
    includeNetWorth?: boolean
    notes?: string
    subtype?: AccountSubtype | null
    cardNetwork: 'generic' | 'visa' | 'mastercard'
    creditCard?: {
      issuer?: string
      credit_limit?: number
      statement_day?: number
      payment_due_day?: number
      grace_period_days?: number
      autopay_mode?: 'off' | 'minimum_due' | 'statement_balance' | 'full_balance'
      minimum_payment_rule?: 'issuer_default' | 'fixed_amount' | 'percentage_of_balance'
      minimum_payment_fixed_amount?: number
    }
  }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(account?.name ?? '')
  const [accountType, setAccountType] = useState(account?.type ?? 'asset')
  const [subtype, setSubtype] = useState<AccountSubtype | 'none'>(
    (account?.subtype as AccountSubtype | undefined) ?? 'none'
  )
  const [cardNetwork, setCardNetwork] = useState<'generic' | 'visa' | 'mastercard'>(
    account?.card_network ?? 'generic'
  )
  const [currencyCode, setCurrencyCode] = useState(account?.currency_code ?? 'HKD')
  const [openingBalance, setOpeningBalance] = useState(
    account ? String(account.current_balance) : '0'
  )
  const [includeNetWorth, setIncludeNetWorth] = useState(account?.include_net_worth ?? true)
  const [notes, setNotes] = useState(account?.notes ?? '')
  const [issuer, setIssuer] = useState(account?.credit_card?.issuer ?? '')
  const [creditLimit, setCreditLimit] = useState(
    account?.credit_card?.credit_limit != null ? String(account.credit_card.credit_limit) : ''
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
  const [minimumPaymentRule, setMinimumPaymentRule] = useState<
    'issuer_default' | 'fixed_amount' | 'percentage_of_balance'
  >(account?.credit_card?.minimum_payment_rule ?? 'issuer_default')
  const [minimumPaymentFixedAmount, setMinimumPaymentFixedAmount] = useState(
    account?.credit_card?.minimum_payment_fixed_amount != null
      ? String(account.credit_card.minimum_payment_fixed_amount)
      : ''
  )
  const nameInputId = useId()
  const openingBalanceInputId = useId()
  const notesInputId = useId()
  const includeNetWorthId = useId()
  const subtypeOptions = ACCOUNT_SUBTYPE_OPTIONS[accountType] ?? []
  const isCreditCard = subtype === 'credit_card'
  const showCardBrandSelector = accountType === 'asset' || accountType === 'liability'

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        const normalizedSubtype = subtype === 'none' ? null : subtype
        const creditCardPayload =
          normalizedSubtype === 'credit_card'
            ? {
                issuer: issuer.trim() || undefined,
                credit_limit: parseOptionalNumber(creditLimit),
                statement_day: parseOptionalNumber(statementDay),
                payment_due_day: parseOptionalNumber(paymentDueDay),
                grace_period_days: parseOptionalNumber(gracePeriodDays),
                autopay_mode: autopayMode,
                minimum_payment_rule: minimumPaymentRule,
                minimum_payment_fixed_amount: parseOptionalNumber(minimumPaymentFixedAmount),
              }
            : undefined
        onSubmit({
          name: name.trim(),
          accountType,
          subtype: normalizedSubtype,
          currencyCode,
          openingBalance: Number.parseFloat(openingBalance) || 0,
          includeNetWorth,
          notes: notes || undefined,
          cardNetwork,
          creditCard: creditCardPayload,
        })
      }}
      className="flex flex-col gap-5"
    >
      <div className="flex flex-col gap-2">
        <Label htmlFor={nameInputId}>Account Name</Label>
        <Input
          id={nameInputId}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Chase Checking"
          required
          autoComplete="off"
        />
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="account-type-select">Type</Label>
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
            <SelectTrigger id="account-type-select" className="w-full">
              <SelectValue placeholder="Select type" />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {ACCOUNT_TYPES.map(({ value, label }) => (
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
          <Select value={currencyCode} onValueChange={setCurrencyCode}>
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
      </div>

      {subtypeOptions.length > 0 ? (
        <div className="flex flex-col gap-2">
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
        <div className="flex flex-col gap-2">
          <Label htmlFor="card-network-select">Card brand</Label>
          <Select
            value={cardNetwork}
            onValueChange={(v) => setCardNetwork(v as 'generic' | 'visa' | 'mastercard')}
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
          <p className="text-xs text-muted-foreground">
            {isCreditCard
              ? 'Card brand stays visual. Limit, billing, and due-date behavior come from the credit-card profile below.'
              : 'Visual only. This does not turn the account into a credit card by itself.'}
          </p>
        </div>
      ) : null}

      {isCreditCard ? (
        <>
          <div className="rounded-xl border border-zinc-200/70 bg-zinc-50/60 p-4">
            <div className="mb-4">
              <div className="text-sm font-medium text-zinc-900">Credit Card Profile</div>
              <p className="text-xs text-zinc-500">
                This stores limit and billing-cycle metadata on the account itself.
              </p>
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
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
                  onChange={(e) => setCreditLimit(e.target.value)}
                  placeholder="e.g. 50000"
                  inputMode="decimal"
                  autoComplete="off"
                />
              </div>
              <MonthlyDayPickerField
                id="credit-card-statement-day"
                label="Statement day"
                value={statementDay}
                onChange={setStatementDay}
                description="Stored as a recurring day-of-month (1-31), not a one-off date."
                emptyLabel="No statement day selected"
              />
              <MonthlyDayPickerField
                id="credit-card-payment-due-day"
                label="Payment due day"
                value={paymentDueDay}
                onChange={setPaymentDueDay}
                description="Stored as a recurring day-of-month (1-31), not a one-off date."
                emptyLabel="No payment due day selected"
              />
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
                <FieldDescription>
                  Days between statement closing and the payment due date when paying the full
                  statement balance should avoid interest.
                </FieldDescription>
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
              <div className="flex flex-col gap-2 md:col-span-2">
                <Label htmlFor="credit-card-minimum-payment-rule">Minimum payment rule</Label>
                <Select
                  value={minimumPaymentRule}
                  onValueChange={(value) =>
                    setMinimumPaymentRule(
                      value as 'issuer_default' | 'fixed_amount' | 'percentage_of_balance'
                    )
                  }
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
                <FieldDescription>
                  Issuer default uses the bank rule. Fixed amount requires a concrete amount below.
                </FieldDescription>
              </div>
              {minimumPaymentRule === 'fixed_amount' ? (
                <div className="flex flex-col gap-2 md:col-span-2">
                  <Label htmlFor="credit-card-minimum-payment-fixed-amount">
                    Fixed minimum payment amount
                  </Label>
                  <Input
                    id="credit-card-minimum-payment-fixed-amount"
                    value={minimumPaymentFixedAmount}
                    onChange={(e) => setMinimumPaymentFixedAmount(e.target.value)}
                    placeholder="e.g. 500"
                    inputMode="decimal"
                    required={minimumPaymentRule === 'fixed_amount'}
                    autoComplete="off"
                  />
                </div>
              ) : null}
            </div>
          </div>
        </>
      ) : null}

      {!account && (
        <div className="flex flex-col gap-2">
          <Label htmlFor={openingBalanceInputId}>Opening Balance</Label>
          <Input
            id={openingBalanceInputId}
            value={openingBalance}
            onChange={(e) => setOpeningBalance(e.target.value)}
            placeholder="0.00"
            className="font-mono tabular-nums"
            inputMode="decimal"
            autoComplete="off"
          />
        </div>
      )}

      <div className="flex items-center gap-2">
        <Checkbox
          id={includeNetWorthId}
          checked={includeNetWorth}
          onCheckedChange={(v) => setIncludeNetWorth(v === true)}
        />
        <Label htmlFor={includeNetWorthId} className="cursor-pointer font-normal">
          Include in Net Worth calculation
        </Label>
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor={notesInputId}>
          Notes <span className="font-normal text-muted-foreground">(Optional)</span>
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

      <Separator />

      <DialogFooter className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit">Save Account</Button>
      </DialogFooter>
    </form>
  )
}
