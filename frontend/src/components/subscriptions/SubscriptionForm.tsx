import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import type { LedgerResponse, SubscriptionResponse } from '@/shared/api/generated/model'
import { useEffect, useState } from 'react'
import { useCreateSubscription, useUpdateSubscription } from './api'

const FREQUENCIES = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
]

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
  const isEdit = !!editing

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

  const { data: accountsData } = useAccountsForType('expense')
  const accounts = accountsData?.source_accounts ?? []

  const effectiveLedgerId = ledgerId || ledgers[0]?.id || ''
  const effectiveAccountId = accountId || accounts[0]?.id || ''

  useEffect(() => {
    if (!accountId && accounts[0]?.id) setAccountId(accounts[0].id)
  }, [accounts, accountId])

  // Reset form when switching between create/edit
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
    }
  }, [open, editing, defaultLedgerId])

  const createSubscription = useCreateSubscription()
  const updateSubscription = useUpdateSubscription()
  const isPending = createSubscription.isPending || updateSubscription.isPending

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name || !amount || !effectiveLedgerId || !effectiveAccountId) return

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
    } catch (err) {
      console.error('Failed to save subscription:', err)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose()
      }}
    >
      <DialogContent aria-describedby={undefined} className="w-full max-w-2xl bg-white border border-zinc-100 rounded-2xl shadow-2xl p-12 max-h-[90vh] overflow-y-auto">
        <DialogHeader className="mb-10">
          <DialogTitle className="text-2xl font-light tracking-tight text-zinc-900">
            {isEdit ? 'Edit Subscription' : 'New Subscription'}
          </DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-10">
          {/* Name */}
          <div className="group relative">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Subscription Name"
              required
              autoFocus
              className="w-full text-4xl font-light tracking-tight border-b border-zinc-100 pb-4 focus:border-zinc-900 focus:outline-none transition-all placeholder:text-zinc-200 bg-transparent"
            />
          </div>

          {/* Amount + Currency */}
          <div className="group relative">
            <div className="relative flex items-baseline gap-3">
              <select
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
                className="text-2xl font-light tracking-tight text-zinc-300 bg-transparent focus:outline-none cursor-pointer appearance-none"
              >
                <option value="HKD">HK$</option>
                <option value="USD">US$</option>
                <option value="CNY">¥</option>
                <option value="EUR">€</option>
                <option value="GBP">£</option>
              </select>
              <input
                type="text"
                inputMode="decimal"
                value={amount}
                onChange={(e) => setAmount(e.target.value.replace(/[^0-9.]/g, ''))}
                placeholder="0.00"
                required
                className="flex-1 text-2xl font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all placeholder:text-zinc-200 bg-transparent tabular-nums"
              />
            </div>
          </div>

          {/* Config grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-x-12 gap-y-8">
            {/* Frequency */}
            <div className="group relative">
              <Label className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3 block">
                Frequency
              </Label>
              <select
                value={frequency}
                onChange={(e) => setFrequency(e.target.value)}
                className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent appearance-none cursor-pointer"
              >
                {FREQUENCIES.map((f) => (
                  <option key={f.value} value={f.value}>
                    {f.label}
                  </option>
                ))}
              </select>
            </div>

            {/* Next billing date */}
            <div className="group relative">
              <Label className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3 block">
                Next Billing Date
              </Label>
              <input
                type="date"
                value={nextBillingDate}
                onChange={(e) => setNextBillingDate(e.target.value)}
                required
                className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent font-mono text-zinc-600"
              />
            </div>

            {/* Ledger (only on create) */}
            {!isEdit && (
              <div className="group relative col-span-full">
                <Label className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3 block">
                  Ledger
                </Label>
                <select
                  value={effectiveLedgerId}
                  onChange={(e) => setLedgerId(e.target.value)}
                  required
                  className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent appearance-none cursor-pointer"
                >
                  <option value="" disabled>
                    Select Ledger
                  </option>
                  {ledgers.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Account */}
            <div className="group relative col-span-full">
              <Label className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3 block">
                Account
              </Label>
              <select
                value={effectiveAccountId}
                onChange={(e) => setAccountId(e.target.value)}
                required
                className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent appearance-none cursor-pointer"
              >
                <option value="" disabled>
                  Select Account
                </option>
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.name} ({acc.currency_code === 'HKD' ? 'HK$' : acc.currency_code})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Toggles */}
          <div className="flex gap-8">
            <div className="flex items-center gap-3">
              <Switch
                id="auto-post"
                checked={autoPost}
                onCheckedChange={setAutoPost}
                className="data-[state=checked]:bg-zinc-900"
              />
              <Label
                htmlFor="auto-post"
                className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-500 cursor-pointer hover:text-zinc-900 transition-colors"
              >
                Auto Post
              </Label>
            </div>

            {isEdit && (
              <div className="flex items-center gap-3">
                <Switch
                  id="active"
                  checked={active}
                  onCheckedChange={setActive}
                  className="data-[state=checked]:bg-zinc-900"
                />
                <Label
                  htmlFor="active"
                  className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-500 cursor-pointer hover:text-zinc-900 transition-colors"
                >
                  Active
                </Label>
              </div>
            )}
          </div>

          <div className="pt-2">
            <Button
              type="submit"
              loading={isPending}
              disabled={!name || !amount || !effectiveAccountId}
              className="w-full bg-zinc-900 hover:bg-black text-white py-5 rounded-full text-[10px] uppercase tracking-[0.2em] font-medium shadow-xl shadow-zinc-900/5 hover:shadow-zinc-900/10 hover:-translate-y-0.5 transition-all duration-300"
            >
              {isEdit ? 'Save Changes' : 'Create Subscription'}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
