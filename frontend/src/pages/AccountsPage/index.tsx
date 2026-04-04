import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import visaLogoUrl from '@/assets/cards/visa-logo.svg'
import { AccountsOverviewSection } from '@/components/accounts/AccountsOverviewSection'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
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
    <div className="bg-white font-sans text-foreground">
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
                      {group.map((account, i) => {
                        const network = resolveCardNetwork(account.card_network, account.name)
                        const isVisa = network === 'visa'
                        const isMC = network === 'mastercard'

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

      <Dialog
        open={dialogOpen}
        onOpenChange={(open) => {
          if (!open) setAccountModal(null)
        }}
      >
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{accountModal === 'create' ? 'New Account' : 'Edit Account'}</DialogTitle>
            <DialogDescription>
              {accountModal === 'create'
                ? 'Add an account to your ledger. Values apply on save.'
                : 'Update account metadata. Balance is not changed here.'}
            </DialogDescription>
          </DialogHeader>
          {accountModal && canonicalLedger ? (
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
                        currency_code: data.currencyCode,
                        opening_balance: data.openingBalance,
                        include_net_worth: data.includeNetWorth,
                        notes: data.notes,
                        card_network: data.cardNetwork,
                      },
                    })
                  } else {
                    await updateAccount.mutateAsync({
                      accountId: accountModal.id,
                      data: {
                        name: data.name,
                        account_role: data.accountType,
                        currency_code: data.currencyCode,
                        include_net_worth: data.includeNetWorth,
                        notes: data.notes,
                        card_network: data.cardNetwork,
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
    cardNetwork: 'generic' | 'visa' | 'mastercard'
  }) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(account?.name ?? '')
  const [accountType, setAccountType] = useState(account?.type ?? 'asset')
  const [cardNetwork, setCardNetwork] = useState<'generic' | 'visa' | 'mastercard'>(
    account?.card_network ?? 'generic'
  )
  const [currencyCode, setCurrencyCode] = useState(account?.currency_code ?? 'HKD')
  const [openingBalance, setOpeningBalance] = useState(
    account ? String(account.current_balance) : '0'
  )
  const [includeNetWorth, setIncludeNetWorth] = useState(account?.include_net_worth ?? true)
  const [notes, setNotes] = useState(account?.notes ?? '')
  const nameInputId = useId()
  const openingBalanceInputId = useId()
  const notesInputId = useId()
  const includeNetWorthId = useId()

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!name.trim()) return
        onSubmit({
          name: name.trim(),
          accountType,
          currencyCode,
          openingBalance: Number.parseFloat(openingBalance) || 0,
          includeNetWorth,
          notes: notes || undefined,
          cardNetwork,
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
          <Select value={accountType} onValueChange={setAccountType}>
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
          Controls the Visa / Mastercard mark on the account card preview.
        </p>
      </div>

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
