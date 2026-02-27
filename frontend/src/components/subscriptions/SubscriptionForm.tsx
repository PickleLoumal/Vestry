import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { Combobox } from '@/components/ui/Combobox'
import { Input } from '@/components/ui/Input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import type { LedgerResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { type FormEvent, useEffect, useMemo, useState } from 'react'
import { useCreateSubscription, useUpdateSubscription } from './api'

const FREQUENCIES = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
] as const

const CURRENCIES = [
  { value: 'HKD', label: 'HK$' },
  { value: 'USD', label: 'US$' },
  { value: 'CNY', label: '¥' },
  { value: 'EUR', label: '€' },
  { value: 'GBP', label: '£' },
] as const

const FIELD_LABEL_CLASS = 'text-[11px] font-medium text-zinc-500 tracking-tight'

function getNextMonthISO(): string {
  const now = new Date()
  now.setMonth(now.getMonth() + 1)
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

interface SubscriptionFormProps {
  open: boolean
  editing?: SubscriptionResponse | null
  defaultLedgerId?: string
  ledgers?: LedgerResponse[]
  onClose: () => void
  onSuccess?: () => void
}

export function SubscriptionForm({
  open,
  editing,
  defaultLedgerId,
  ledgers = [],
  onClose,
  onSuccess,
}: SubscriptionFormProps) {
  const isEdit = Boolean(editing)

  const [name, setName] = useState(editing?.name ?? '')
  const [amount, setAmount] = useState(editing?.amount ? String(editing.amount) : '')
  const [currency, setCurrency] = useState(editing?.currency ?? 'HKD')
  const [frequency, setFrequency] = useState(editing?.frequency ?? 'monthly')
  const [nextBillingDate, setNextBillingDate] = useState(
    editing?.next_billing_date ?? getNextMonthISO()
  )
  const [accountId, setAccountId] = useState(editing?.account_id ?? '')
  const [ledgerId, setLedgerId] = useState(editing?.ledger_id ?? defaultLedgerId ?? '')
  const [autoPost, setAutoPost] = useState(editing?.auto_post ?? true)
  const [active, setActive] = useState(editing?.active ?? true)
  const [submitError, setSubmitError] = useState<string | null>(null)

  const { data: accountsData } = useAccountsForType('expense')
  const accounts = accountsData?.source_accounts ?? []

  const effectiveLedgerId = ledgerId || ledgers[0]?.id || ''
  const effectiveAccountId = accountId || accounts[0]?.id || ''

  const ledgerOptions = useMemo(
    () => ledgers.map((ledger) => ({ value: ledger.id, label: ledger.name })),
    [ledgers]
  )

  const accountOptions = useMemo(
    () =>
      accounts.map((account) => ({
        value: account.id,
        label: `${account.name} (${account.currency_code === 'HKD' ? 'HK$' : account.currency_code})`,
        keywords: [account.name, account.currency_code],
      })),
    [accounts]
  )

  useEffect(() => {
    if (!accountId && accounts[0]?.id) {
      setAccountId(accounts[0].id)
    }
  }, [accounts, accountId])

  useEffect(() => {
    if (open) {
      setName(editing?.name ?? '')
      setAmount(editing?.amount ? String(editing.amount) : '')
      setCurrency(editing?.currency ?? 'HKD')
      setFrequency(editing?.frequency ?? 'monthly')
      setNextBillingDate(editing?.next_billing_date ?? getNextMonthISO())
      setAccountId(editing?.account_id ?? '')
      setLedgerId(editing?.ledger_id ?? defaultLedgerId ?? '')
      setAutoPost(editing?.auto_post ?? true)
      setActive(editing?.active ?? true)
      setSubmitError(null)
    }
  }, [open, editing, defaultLedgerId])

  const createSubscription = useCreateSubscription()
  const updateSubscription = useUpdateSubscription()
  const isPending = createSubscription.isPending || updateSubscription.isPending

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setSubmitError(null)

    if (!name || !amount || !effectiveLedgerId || !effectiveAccountId) {
      setSubmitError('Please fill all required fields before saving.')
      return
    }

    try {
      if (isEdit && editing) {
        await updateSubscription.mutateAsync({
          id: editing.id,
          ledgerId: editing.ledger_id,
          name,
          amount: Number.parseFloat(amount),
          currency,
          frequency,
          next_billing_date: nextBillingDate,
          account_id: effectiveAccountId,
          auto_post: autoPost,
          active,
        })
      } else {
        await createSubscription.mutateAsync({
          ledger_id: effectiveLedgerId,
          name,
          amount: Number.parseFloat(amount),
          currency,
          frequency,
          next_billing_date: nextBillingDate,
          account_id: effectiveAccountId,
          auto_post: autoPost,
          active,
        })
      }

      onSuccess?.()
      onClose()
    } catch {
      setSubmitError('Failed to save subscription. Please try again.')
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
    >
      <DialogContent className="max-h-[92vh] max-w-2xl overflow-y-auto border-0 bg-transparent p-0 shadow-none font-sans tracking-[-0.01em]">
        <DialogHeader className="sr-only">
          <DialogTitle>{isEdit ? 'Edit Subscription' : 'Create Subscription'}</DialogTitle>
          <DialogDescription>Subscription form</DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit}>
          <Card className="bg-white shadow-none">
            <CardHeader className="space-y-3 pb-8">
              <CardTitle className="text-2xl font-semibold tracking-tight text-zinc-900">
                {isEdit ? 'Edit Subscription' : 'Create Subscription'}
              </CardTitle>
              <p className="text-sm text-zinc-500">
                Configure recurring charges and optional automatic posting.
              </p>
            </CardHeader>

            <CardContent className="space-y-10">
              {submitError && (
                <Alert variant="destructive" className="border-red-200 bg-red-50 text-red-700">
                  <AlertTitle>Unable to save</AlertTitle>
                  <AlertDescription>{submitError}</AlertDescription>
                </Alert>
              )}

              <div className="space-y-3">
                <Label htmlFor="subscription-name" className={FIELD_LABEL_CLASS}>
                  Name
                </Label>
                <Input
                  id="subscription-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  name="subscriptionName"
                  autoComplete="off"
                  placeholder="Netflix, Figma, AWS…"
                  required
                  autoFocus
                  className="border-0 bg-white shadow-none focus-visible:bg-white"
                />
              </div>

              <div className="grid grid-cols-1 gap-5 md:grid-cols-[140px_1fr]">
                <div className="space-y-3">
                  <Label className={FIELD_LABEL_CLASS}>Currency</Label>
                  <Select value={currency} onValueChange={setCurrency}>
                    <SelectTrigger className="border-0 bg-white shadow-none focus:ring-zinc-300">
                      <SelectValue placeholder="Currency" />
                    </SelectTrigger>
                    <SelectContent>
                      {CURRENCIES.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-3">
                  <Label htmlFor="subscription-amount" className={FIELD_LABEL_CLASS}>
                    Amount
                  </Label>
                  <Input
                    id="subscription-amount"
                    type="text"
                    inputMode="decimal"
                    name="amount"
                    autoComplete="off"
                    value={amount}
                    onChange={(event) => setAmount(event.target.value.replace(/[^0-9.]/g, ''))}
                    placeholder="0.00…"
                    required
                    className="border-0 bg-white shadow-none focus-visible:bg-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                <div className="space-y-3">
                  <Label className={FIELD_LABEL_CLASS}>Frequency</Label>
                  <Select value={frequency} onValueChange={setFrequency}>
                    <SelectTrigger className="border-0 bg-white shadow-none focus:ring-zinc-300">
                      <SelectValue placeholder="Select frequency" />
                    </SelectTrigger>
                    <SelectContent>
                      {FREQUENCIES.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-3">
                  <Label htmlFor="subscription-next-billing-date" className={FIELD_LABEL_CLASS}>
                    Next billing date
                  </Label>
                  <Input
                    id="subscription-next-billing-date"
                    type="date"
                    name="nextBillingDate"
                    value={nextBillingDate}
                    onChange={(event) => setNextBillingDate(event.target.value)}
                    required
                    className="border-0 bg-white shadow-none focus-visible:bg-white"
                  />
                </div>
              </div>

              {!isEdit && (
                <div className="space-y-3">
                  <Label className={FIELD_LABEL_CLASS}>Ledger</Label>
                  <Combobox
                    value={effectiveLedgerId || undefined}
                    onValueChange={setLedgerId}
                    options={ledgerOptions}
                    disabled={ledgerOptions.length === 0}
                    placeholder="Select ledger"
                    searchPlaceholder="Search ledgers"
                    emptyText="No ledger found"
                    triggerClassName="border-0 bg-white shadow-none hover:bg-white"
                  />
                </div>
              )}

              <div className="space-y-3">
                <Label className={FIELD_LABEL_CLASS}>Account</Label>
                <Combobox
                  value={effectiveAccountId || undefined}
                  onValueChange={setAccountId}
                  options={accountOptions}
                  disabled={accountOptions.length === 0}
                  placeholder="Select account"
                  searchPlaceholder="Search accounts"
                  emptyText="No account found"
                  triggerClassName="border-0 bg-white shadow-none hover:bg-white"
                />
              </div>

              <Separator className="bg-zinc-100" />

              <div className="flex flex-wrap items-center gap-8 text-sm text-zinc-700">
                <div className="flex items-center gap-3">
                  <Switch
                    id="subscription-auto-post"
                    checked={autoPost}
                    onCheckedChange={setAutoPost}
                  />
                  <Label htmlFor="subscription-auto-post" className="cursor-pointer">
                    Auto post
                  </Label>
                </div>

                {isEdit && (
                  <div className="flex items-center gap-3">
                    <Switch id="subscription-active" checked={active} onCheckedChange={setActive} />
                    <Label htmlFor="subscription-active" className="cursor-pointer">
                      Active
                    </Label>
                  </div>
                )}
              </div>
            </CardContent>

            <CardFooter className="justify-end gap-3 pt-2">
              <Button type="button" variant="ghost" onClick={onClose} className="shadow-none">
                Cancel
              </Button>
              <Button
                type="submit"
                loading={isPending}
                disabled={!name || !amount || !effectiveAccountId || isPending}
                className="shadow-none"
              >
                {isEdit ? 'Save changes' : 'Create subscription'}
              </Button>
            </CardFooter>
          </Card>
        </form>
      </DialogContent>
    </Dialog>
  )
}
