import { useState, useEffect } from 'react'
import { Button } from '../ui/Button'
import { TransactionTypeSelector, type TransactionType } from './TransactionTypeSelector'
import { useAccountsForType, useCategories, useCreateTransaction } from './api'
import { cn } from '../../lib/utils'

interface QuickAddFormProps {
  onSuccess?: () => void
  className?: string
}

function getTodayISO(): string {
  return new Date().toISOString().split('T')[0]
}

export function QuickAddForm({ onSuccess, className }: QuickAddFormProps) {
  // Form state
  const [type, setType] = useState<TransactionType>('expense')
  const [amount, setAmount] = useState('')
  const [description, setDescription] = useState('')
  const [date, setDate] = useState(getTodayISO())
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [destinationAccountId, setDestinationAccountId] = useState('')
  const [categoryName, setCategoryName] = useState('')
  const [tags, setTags] = useState('')

  // API queries
  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType(type)
  const { data: categoriesData } = useCategories()
  const createTransaction = useCreateTransaction()

  // Reset account selections when type changes
  useEffect(() => {
    setSourceAccountId('')
    setDestinationAccountId('')
  }, [type])

  // Auto-select first account when accounts load
  useEffect(() => {
    if (accountsData?.source_accounts?.length && !sourceAccountId) {
      setSourceAccountId(accountsData.source_accounts[0].id)
    }
    if (accountsData?.destination_accounts?.length && !destinationAccountId) {
      setDestinationAccountId(accountsData.destination_accounts[0].id)
    }
  }, [accountsData, sourceAccountId, destinationAccountId])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    if (!amount || !description || !sourceAccountId || !destinationAccountId) {
      return
    }

    try {
      const result = await createTransaction.mutateAsync({
        type,
        amount: parseFloat(amount),
        description,
        date,
        source_account_id: parseInt(sourceAccountId, 10),
        destination_account_id: parseInt(destinationAccountId, 10),
        category_name: categoryName || null,
        tags: tags ? tags.split(',').map((t) => t.trim()).filter(Boolean) : [],
      })

      if (result.success) {
        // Reset form
        setAmount('')
        setDescription('')
        setDate(getTodayISO())
        setCategoryName('')
        setTags('')
        onSuccess?.()
      }
    } catch (error) {
      console.error('Failed to create transaction:', error)
    }
  }

  const sourceAccounts = accountsData?.source_accounts || []
  const destAccounts = accountsData?.destination_accounts || []
  const categories = categoriesData?.categories || []

  // Show category field for expense and income, not for transfer
  const showCategory = type !== 'transfer'

  // Dynamic labels based on type
  const sourceLabel = type === 'income' ? 'Source' : 'From'
  const destLabel = type === 'income' ? 'To' : type === 'transfer' ? 'To' : 'Account'

  return (
    <div className={cn('bg-white p-12 lg:p-20 min-h-screen flex flex-col justify-center relative overflow-hidden', className)}>
      {/* Background Noise Texture */}
      <div className="absolute inset-0 bg-noise opacity-50 pointer-events-none" />

      <form onSubmit={handleSubmit} className="max-w-xl w-full mx-auto space-y-20 relative z-10">
        
        {/* Header / Type Selector */}
        <div className="space-y-8 animate-slide-up" style={{ animationDelay: '0.1s' }}>
          <TransactionTypeSelector
            value={type}
            onChange={setType}
            disabled={createTransaction.isPending}
          />
        </div>

        {/* Amount Input - The Hero */}
        <div className="relative group animate-slide-up" style={{ animationDelay: '0.2s' }}>
          <input
            type="number"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="0.00"
            step="0.01"
            min="0"
            required
            autoFocus
            disabled={createTransaction.isPending}
            className={cn(
              'w-full py-4 text-8xl lg:text-9xl font-light tracking-tighter bg-transparent',
              'border-none focus:outline-none focus:ring-0',
              'placeholder:text-zinc-100 text-zinc-900',
              'transition-colors duration-300',
              'disabled:opacity-50'
            )}
          />
          <span className="absolute top-4 -left-16 text-3xl text-zinc-200 font-light mt-6 select-none transition-colors group-hover:text-zinc-300">
            HK$
          </span>
        </div>

        {/* Main Details Grid */}
        <div className="grid grid-cols-1 gap-16 animate-slide-up" style={{ animationDelay: '0.3s' }}>
          
          {/* Description */}
          <div className="group relative">
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What is this for?"
              required
              disabled={createTransaction.isPending}
              className="w-full text-3xl font-light border-b border-zinc-100 pb-4 focus:border-zinc-900 focus:outline-none transition-all placeholder:text-zinc-200 bg-transparent"
            />
            <span className="absolute bottom-0 left-0 w-full h-px bg-zinc-900 scale-x-0 group-focus-within:scale-x-100 transition-transform duration-500 origin-left" />
          </div>

          {/* Date & Accounts Row */}
          <div className="grid grid-cols-2 gap-x-16 gap-y-16">
            
            {/* Date */}
            <div className="group relative">
              <label className="block text-[10px] uppercase tracking-[0.2em] text-zinc-400 mb-4 transition-colors group-focus-within:text-zinc-900">Date</label>
              <input
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                disabled={createTransaction.isPending}
                className="w-full text-lg font-light border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-colors bg-transparent font-mono"
              />
            </div>

            {/* Tags */}
            <div className="group relative">
               <label className="block text-[10px] uppercase tracking-[0.2em] text-zinc-400 mb-4 transition-colors group-focus-within:text-zinc-900">Tags</label>
               <input
                value={tags}
                onChange={(e) => setTags(e.target.value)}
                placeholder="optional"
                disabled={createTransaction.isPending}
                className="w-full text-lg font-light border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-colors placeholder:text-zinc-200 bg-transparent font-mono"
              />
            </div>

            {/* Source Account */}
            <div className="group relative">
              <label className="block text-[10px] uppercase tracking-[0.2em] text-zinc-400 mb-4 transition-colors group-focus-within:text-zinc-900">{sourceLabel}</label>
              <div className="relative">
                <select
                  value={sourceAccountId}
                  onChange={(e) => setSourceAccountId(e.target.value)}
                  disabled={createTransaction.isPending || accountsLoading}
                  className="w-full text-lg font-light border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer pr-8"
                >
                  <option value="" disabled>{accountsLoading ? 'Loading...' : 'Select'}</option>
                  {sourceAccounts.map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </select>
                <div className="absolute right-0 top-1/2 -translate-y-1/2 pointer-events-none text-zinc-300">
                  ↓
                </div>
              </div>
            </div>

            {/* Destination Account */}
            <div className="group relative">
              <label className="block text-[10px] uppercase tracking-[0.2em] text-zinc-400 mb-4 transition-colors group-focus-within:text-zinc-900">{destLabel}</label>
              <div className="relative">
                <select
                  value={destinationAccountId}
                  onChange={(e) => setDestinationAccountId(e.target.value)}
                  disabled={createTransaction.isPending || accountsLoading}
                  className="w-full text-lg font-light border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer pr-8"
                >
                  <option value="" disabled>{accountsLoading ? 'Loading...' : 'Select'}</option>
                  {destAccounts.map((acc) => (
                    <option key={acc.id} value={acc.id}>
                      {acc.name}
                    </option>
                  ))}
                </select>
                <div className="absolute right-0 top-1/2 -translate-y-1/2 pointer-events-none text-zinc-300">
                  ↓
                </div>
              </div>
            </div>
          </div>

          {/* Category (Conditional) */}
          {showCategory && (
            <div className="group relative animate-fade-in">
              <label className="block text-[10px] uppercase tracking-[0.2em] text-zinc-400 mb-4 transition-colors group-focus-within:text-zinc-900">Category</label>
              <div className="relative">
                <select
                  value={categoryName}
                  onChange={(e) => setCategoryName(e.target.value)}
                  disabled={createTransaction.isPending}
                  className="w-full text-lg font-light border-b border-zinc-100 pb-2 focus:border-zinc-900 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer pr-8"
                >
                  <option value="" className="text-zinc-300">Uncategorized</option>
                  {categories.map((cat) => (
                    <option key={cat.id} value={cat.name}>
                      {cat.name}
                    </option>
                  ))}
                </select>
                <div className="absolute right-0 top-1/2 -translate-y-1/2 pointer-events-none text-zinc-300">
                  ↓
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Action Bar */}
        <div className="pt-12 flex items-center justify-between animate-slide-up" style={{ animationDelay: '0.4s' }}>
          <div className="text-xs text-zinc-400 font-mono tracking-widest">
            {createTransaction.isPending ? 'SAVING...' : 
             createTransaction.isSuccess ? 'SAVED' : 
             'PRESS ENTER TO SAVE'}
          </div>
          
          <Button
            type="submit"
            loading={createTransaction.isPending}
            disabled={!amount || !description || !sourceAccountId || !destinationAccountId}
            className={cn(
              "bg-zinc-900 hover:bg-black text-white px-10 py-6 rounded-full text-xs uppercase tracking-[0.2em] font-medium transition-all duration-500",
              "hover:scale-105 active:scale-95 disabled:opacity-0 disabled:scale-90 disabled:translate-y-4"
            )}
          >
            Save Transaction
          </Button>
        </div>

        {/* Error Message */}
        {createTransaction.isError && (
          <p className="text-red-500 text-xs font-mono text-center animate-fade-in">
            {createTransaction.error?.message || 'Something went wrong'}
          </p>
        )}
      </form>
    </div>
  )
}
