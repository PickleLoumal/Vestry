import { useState } from 'react'
import { X } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { useCreatePiggyBank } from './api'
import { useAccountsForType } from '@/components/transactions/api'

interface CreatePiggyBankFormProps {
  onClose: () => void
  onSuccess?: () => void
}

function getTodayISO(): string {
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function CreatePiggyBankForm({ onClose, onSuccess }: CreatePiggyBankFormProps) {
  const [name, setName] = useState('')
  const [targetAmount, setTargetAmount] = useState('')
  const [accountId, setAccountId] = useState('')
  const [startDate, setStartDate] = useState(getTodayISO())
  const [targetDate, setTargetDate] = useState('')
  const [notes, setNotes] = useState('')
  
  const createPiggyBank = useCreatePiggyBank()
  // Piggy banks are usually linked to asset accounts
  const { data: accountsData } = useAccountsForType('transfer') 
  const accounts = accountsData?.source_accounts || []

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name || !accountId) return

    try {
      await createPiggyBank.mutateAsync({
        name,
        account_id: accountId,
        target_amount: targetAmount ? parseFloat(targetAmount) : undefined,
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

  return (
    <div className="relative h-full flex flex-col">
      <div className="flex justify-between items-center mb-12">
        <h2 className="text-2xl font-light tracking-tight text-zinc-900">New Savings Goal</h2>
        <button onClick={onClose} className="text-zinc-400 hover:text-zinc-900 transition-colors p-2 -mr-2">
          <X className="w-6 h-6" />
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-12 flex-1">
        {/* Primary Info */}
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
              <span className="absolute left-0 top-1/2 -translate-y-1/2 text-2xl font-light tracking-tight text-zinc-300">HK$</span>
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

        {/* Configuration Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-12 gap-y-8">
          <div className="group relative col-span-full">
            <label className="block text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3">Linked Account</label>
            <select
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
              required
              className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent appearance-none cursor-pointer"
            >
              <option value="" disabled>Select Account</option>
              {accounts.map((acc) => (
                <option key={acc.id} value={acc.id}>
                  {acc.name} ({acc.currency_code === 'HKD' ? 'HK$' : acc.currency_code})
                </option>
              ))}
            </select>
          </div>

          <div className="group relative">
            <label className="block text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3">Start Date</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent font-mono text-zinc-600"
            />
          </div>

          <div className="group relative">
            <label className="block text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 mb-3">Target Date</label>
            <input
              type="date"
              value={targetDate}
              onChange={(e) => setTargetDate(e.target.value)}
              className="w-full text-lg font-light tracking-tight border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-all bg-transparent font-mono text-zinc-600"
            />
          </div>
        </div>

        {/* Optional Notes */}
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
            loading={createPiggyBank.isPending}
            disabled={!name || !accountId}
            className="w-full bg-zinc-900 hover:bg-black text-white py-5 rounded-full text-[10px] uppercase tracking-[0.2em] font-medium shadow-xl shadow-zinc-900/5 hover:shadow-zinc-900/10 hover:-translate-y-0.5 transition-all duration-300"
          >
            Create Goal
          </Button>
        </div>
      </form>
    </div>
  )
}
