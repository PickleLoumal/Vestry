import { AccountsOverviewSection } from '@/components/accounts/AccountsOverviewSection'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { CreditCardVisual, resolveCardNetwork } from '@/components/accounts/CreditCardVisual'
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
import {
  useCreateAccountAccountsPost,
  useCreateLedgerLedgersPost,
  useListAccountsAccountsGet,
  useListLedgersLedgersGet,
  useUpdateAccountAccountsAccountIdPut,
} from '@/shared/api'
import type { AccountResponse, LedgerResponse } from '@/shared/api'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowDownToLine, ArrowUpFromLine, CreditCard, Landmark, Plus, Wallet } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router-dom'

const CURRENCIES = ['HKD', 'USD', 'CNY', 'JPY', 'EUR', 'GBP'] as const
const ACCOUNT_TYPES = [
  {
    value: 'asset',
    label: 'Assets',
    icon: Landmark,
    color: 'text-emerald-600',
    bg: 'bg-emerald-50',
  },
  {
    value: 'liability',
    label: 'Liabilities',
    icon: CreditCard,
    color: 'text-rose-600',
    bg: 'bg-rose-50',
  },
  {
    value: 'income',
    label: 'Income',
    icon: ArrowDownToLine,
    color: 'text-blue-600',
    bg: 'bg-blue-50',
  },
  {
    value: 'expense',
    label: 'Expenses',
    icon: ArrowUpFromLine,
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
  const overviewAccounts = [...accounts].sort((a, b) => {
    const aPriority = a.type === 'asset' || a.type === 'liability' ? 0 : 1
    const bPriority = b.type === 'asset' || b.type === 'liability' ? 0 : 1
    if (aPriority !== bPriority) return aPriority - bPriority
    return a.name.localeCompare(b.name)
  })

  return (
    <div className="bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Accounts' }]}
        actions={
          !canonicalLedger ? (
            <Button type="button" size="sm" onClick={handleInitializeSystem}>
              <Wallet data-icon="inline-start" />
              Initialize System
            </Button>
          ) : null
        }
      />

      <main className="p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text">
        {!canonicalLedger ? (
          <Card className="border-dashed">
            <CardContent className="flex flex-col items-center p-12 text-center">
              <Wallet className="mb-4 h-8 w-8 text-muted-foreground" />
              <h3 className="mb-1 text-sm font-medium">System Not Initialized</h3>
              <p className="text-sm text-muted-foreground">
                Please initialize the system to start creating accounts.
              </p>
            </CardContent>
          </Card>
        ) : overviewAccounts.length === 0 ? (
          <Card className="border-dashed">
            <CardContent className="flex flex-col items-center gap-3 p-12 text-center">
              <CreditCard className="h-8 w-8 text-muted-foreground" />
              <div className="space-y-1">
                <h3 className="text-sm font-medium">No Accounts Yet</h3>
                <p className="text-sm text-muted-foreground">
                  Create your first account card to start building the overview.
                </p>
              </div>
            </CardContent>
          </Card>
        ) : (
          <div className="flex flex-col gap-6">
            <AccountsOverviewSection ledger={canonicalLedger} accounts={accounts} />

            <p className="text-sm text-muted-foreground">
              Tap a card for recent activity and details.
            </p>

            <div className="grid grid-cols-1 justify-items-center gap-x-8 gap-y-10 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
              {overviewAccounts.map((account) => {
                const network = resolveCardNetwork(account.card_network, account.name)

                return (
                  <div
                    key={account.id}
                    className="flex w-full max-w-[360px] flex-col gap-3"
                  >
                    <Link
                      to={`/accounts/${account.id}`}
                      className="block w-full"
                    >
                      <CreditCardVisual
                        balance={account.current_balance}
                        currencyCode={account.currency_code}
                        network={network}
                      />
                    </Link>

                    <div className="flex items-start justify-between gap-4 px-0.5">
                      <div className="min-w-0 space-y-1">
                        <div className="truncate text-sm font-medium text-zinc-900">
                          {account.name}
                        </div>
                        <div className="flex items-center gap-2 text-xs text-zinc-500">
                          <span className="capitalize">{account.type}</span>
                          <span className="text-zinc-300">•</span>
                          <span>{account.currency_code}</span>
                          {!account.include_net_worth ? (
                            <>
                              <span className="text-zinc-300">•</span>
                              <span>Excluded</span>
                            </>
                          ) : null}
                        </div>
                      </div>

                      <div className="text-right">
                        <div className="font-mono text-sm font-medium tabular-nums text-zinc-900">
                          {formatMoney(account.current_balance, account.currency_code)}
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })}

              <div className="flex w-full max-w-[360px] flex-col">
                <button
                  type="button"
                  onClick={() => setAccountModal('create')}
                  className="flex aspect-[85.6/53.98] w-full flex-col items-center justify-center rounded-[10px] border-2 border-dashed border-zinc-200 bg-transparent text-zinc-500 transition-colors hover:border-zinc-300 hover:text-zinc-900"
                >
                  <Plus className="mb-2 h-8 w-8" />
                  <span className="text-sm font-medium">New Account</span>
                </button>
              </div>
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
  const [cardNetwork, setCardNetwork] = useState<
    'generic' | 'visa' | 'mastercard'
  >(account?.card_network ?? 'generic')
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
          onValueChange={(v) =>
            setCardNetwork(v as 'generic' | 'visa' | 'mastercard')
          }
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
