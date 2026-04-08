import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'
import { X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useCreatePiggyBank } from './api'
import { accountIdsReservedByOtherGoals, type PiggyBank } from './types'

interface CreatePiggyBankFormProps {
  onClose: () => void
  onSuccess?: () => void
  /** Other goals (to disable accounts already linked elsewhere). */
  existingGoals?: PiggyBank[]
}

function getTodayISO(): string {
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function CreatePiggyBankForm({
  onClose,
  onSuccess,
  existingGoals = [],
}: CreatePiggyBankFormProps) {
  const [name, setName] = useState('')
  const [targetAmount, setTargetAmount] = useState('')
  const [selectedAccountIds, setSelectedAccountIds] = useState<Set<string>>(() => new Set())
  const [countLedgerBalanceIds, setCountLedgerBalanceIds] = useState<Set<string>>(() => new Set())
  const prevSelectedCountRef = useRef(0)
  const [accountError, setAccountError] = useState<string | null>(null)
  const [startDate, setStartDate] = useState(getTodayISO())
  const [targetDate, setTargetDate] = useState('')
  const [notes, setNotes] = useState('')

  const createPiggyBank = useCreatePiggyBank()
  const { data: accountsData } = useAccountsForType('transfer')
  const accounts = accountsData?.source_accounts || []

  const toggleAccount = (id: string) => {
    setAccountError(null)
    setSelectedAccountIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const reservedByGoal = useMemo(
    () => accountIdsReservedByOtherGoals(existingGoals),
    [existingGoals]
  )

  const selectedMeta = useMemo(() => {
    const sel = accounts.filter((a) => selectedAccountIds.has(a.id))
    const curs = new Set(sel.map((a) => a.currency_code))
    return { sel, mixedCurrency: curs.size > 1 }
  }, [accounts, selectedAccountIds])

  useEffect(() => {
    const n = selectedAccountIds.size
    const prev = prevSelectedCountRef.current
    prevSelectedCountRef.current = n

    if (n === 0) {
      setCountLedgerBalanceIds(new Set())
      return
    }
    if (prev === 1 && n >= 2) {
      setCountLedgerBalanceIds(new Set())
      return
    }
    setCountLedgerBalanceIds((prevIds) => new Set([...prevIds].filter((id) => selectedAccountIds.has(id))))
  }, [selectedAccountIds])

  const toggleCountLedgerBalance = (id: string) => {
    setCountLedgerBalanceIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name || selectedAccountIds.size === 0) return
    if (selectedMeta.mixedCurrency) {
      setAccountError('Linked accounts must use the same currency.')
      return
    }

    try {
      const ids = Array.from(selectedAccountIds)
      const include_ledger_balance_by_account_id = Object.fromEntries(
        ids.map((id) => [id, countLedgerBalanceIds.has(id)] as const)
      )

      await createPiggyBank.mutateAsync({
        name,
        account_ids: ids,
        include_ledger_balance_by_account_id,
        target_amount: targetAmount ? Number.parseFloat(targetAmount) : undefined,
        start_date: startDate || undefined,
        target_date: targetDate || undefined,
        notes: notes || undefined,
      })
      onSuccess?.()
      onClose()
    } catch (error) {
      console.error('Failed to create piggy bank:', error)
    }
  }

  const canSubmit =
    !!name && selectedAccountIds.size > 0 && !selectedMeta.mixedCurrency && !createPiggyBank.isPending

  return (
    <div className="relative h-full flex flex-col">
      <div className="flex justify-between items-center mb-12">
        <h2 className="text-2xl font-light tracking-tight text-zinc-900">New Savings Goal</h2>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={onClose}
          className="-mr-2 text-zinc-400 hover:text-zinc-900"
          aria-label="Close"
        >
          <X className="h-6 w-6" />
        </Button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-12 flex-1">
        <div className="space-y-8">
          <div className="group relative">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Goal Name"
              required
              autoFocus
              className="w-full text-4xl font-light tracking-tight border-b border-zinc-100 pb-4 focus:border-zinc-900 focus:outline-none transition-all placeholder:text-zinc-200 bg-transparent"
            />
          </div>

          <div className="group relative">
            <div className="relative">
              <span className="absolute left-0 top-1/2 -translate-y-1/2 text-2xl font-light tracking-tight text-zinc-300">
                HK$
              </span>
              <input
                type="text"
                inputMode="decimal"
                value={targetAmount}
                onChange={(e) => setTargetAmount(e.target.value.replace(/[^0-9.]/g, ''))}
                placeholder="Target Amount"
                className="w-full text-2xl font-light tracking-tight border-b border-zinc-100 pb-2 pl-14 focus:border-zinc-900 focus:outline-none transition-all placeholder:text-zinc-200 bg-transparent"
              />
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-12 gap-y-8">
          <div className="group relative col-span-full">
            <label className="block text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3">
              Linked accounts
            </label>
            <p className="text-xs text-zinc-500 font-light mb-3">
              Each account can only belong to one goal. Select one or more asset accounts (same currency).
              Optionally tick{' '}
              <span className="text-zinc-700">Include current balance in goal progress</span> per account when
              you want that account&apos;s ledger balance reflected in progress (off by default).
            </p>
            <div className="max-h-48 overflow-y-auto space-y-2 border-b border-zinc-100 pb-2">
              {accounts.length === 0 ? (
                <p className="text-sm text-zinc-400 font-light">No accounts available.</p>
              ) : (
                accounts.map((acc) => {
                  const checked = selectedAccountIds.has(acc.id)
                  const takenBy = reservedByGoal.get(acc.id)
                  const rowLocked = Boolean(takenBy) && !checked
                  return (
                    <div
                      key={acc.id}
                      className={cn(
                        'rounded-md px-2 py-2 text-lg font-light tracking-tight',
                        rowLocked ? 'opacity-50' : '',
                        checked ? 'bg-zinc-50' : 'hover:bg-zinc-50/80'
                      )}
                    >
                      <label
                        className={cn(
                          'flex items-center gap-3',
                          rowLocked ? 'cursor-not-allowed' : 'cursor-pointer'
                        )}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={rowLocked}
                          onChange={() => toggleAccount(acc.id)}
                          className="h-4 w-4 rounded border-zinc-300"
                        />
                        <span className="flex-1 text-zinc-900">
                          {acc.name}{' '}
                          <span className="text-zinc-400 text-sm">
                            ({acc.currency_code === 'HKD' ? 'HK$' : acc.currency_code})
                          </span>
                          {takenBy ? (
                            <span className="block text-xs text-zinc-400 font-light mt-0.5">
                              In use by goal «{takenBy}»
                            </span>
                          ) : null}
                        </span>
                      </label>
                      {checked ? (
                        <label className="mt-2 ml-7 flex cursor-pointer items-center gap-2 text-sm font-light text-zinc-600">
                          <input
                            type="checkbox"
                            checked={countLedgerBalanceIds.has(acc.id)}
                            onChange={() => toggleCountLedgerBalance(acc.id)}
                            className="h-3.5 w-3.5 rounded border-zinc-300"
                          />
                          <span>Include current balance in goal progress</span>
                        </label>
                      ) : null}
                    </div>
                  )
                })
              )}
            </div>
            {accountError ? (
              <p className="mt-2 text-xs text-red-600 font-light">{accountError}</p>
            ) : null}
            {selectedMeta.mixedCurrency ? (
              <p className="mt-2 text-xs text-red-600 font-light">
                All selected accounts must share one currency.
              </p>
            ) : null}
          </div>

          <div className="group relative">
            <label className="block text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3">
              Start Date
            </label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent font-mono text-zinc-600"
            />
          </div>

          <div className="group relative">
            <label className="block text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3">
              Target Date
            </label>
            <input
              type="date"
              value={targetDate}
              onChange={(e) => setTargetDate(e.target.value)}
              className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent font-mono text-zinc-600"
            />
          </div>
        </div>

        <div className="group relative">
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Add notes..."
            rows={2}
            className="w-full text-base font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent placeholder:text-zinc-200 resize-none"
          />
        </div>

        <div className="pt-4">
          <Button
            type="submit"
            disabled={!canSubmit}
            aria-busy={createPiggyBank.isPending}
            className="h-auto w-full rounded-full bg-zinc-900 py-5 text-[10px] font-medium uppercase tracking-[0.2em] text-white shadow-xl shadow-zinc-900/5 transition-all duration-300 hover:-translate-y-0.5 hover:bg-black hover:shadow-zinc-900/10"
          >
            {createPiggyBank.isPending ? (
              <>
                <Spinner data-icon="inline-start" className="text-white" />
                Create Goal
              </>
            ) : (
              'Create Goal'
            )}
          </Button>
        </div>
      </form>
    </div>
  )
}
