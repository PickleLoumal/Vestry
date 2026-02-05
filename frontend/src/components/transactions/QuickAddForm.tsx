import { useState, useEffect } from 'react'
import { Button } from '../ui/Button'
import { TransactionTypeSelector, type TransactionType } from './TransactionTypeSelector'
import { useAccountsForType, useCategories, useCreateTransaction, useUpdateTransaction } from './api'
import { cn } from '../../lib/utils'
import type { TransactionResponse } from './types'

interface QuickAddFormProps {
  editingTransaction?: TransactionResponse | null
  onSuccess?: () => void
  onCancelEdit?: () => void
  className?: string
}

function getTodayISO(): string {
  // Use local date, not UTC, to avoid timezone issues
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function QuickAddForm({ editingTransaction, onSuccess, onCancelEdit, className }: QuickAddFormProps) {
  const isEditing = !!editingTransaction

  // Form state
  const [type, setType] = useState<TransactionType>('expense')
  const [amount, setAmount] = useState('')
  const [description, setDescription] = useState('')
  const [date, setDate] = useState(getTodayISO())
  const [sourceAccountId, setSourceAccountId] = useState('')
  const [destinationAccountId, setDestinationAccountId] = useState('')
  const [categoryName, setCategoryName] = useState('')
  const [tag, setTag] = useState('日常开支')

  // API queries
  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType(type)
  const { data: categoriesData } = useCategories()
  const createTransaction = useCreateTransaction()
  const updateTransaction = useUpdateTransaction()

  // Populate form when editing
  useEffect(() => {
    if (editingTransaction) {
      setType(editingTransaction.type as TransactionType)
      setAmount(String(editingTransaction.amount))
      setDescription(editingTransaction.description)
      setDate(editingTransaction.date)
      setCategoryName(editingTransaction.category || '')
      setTag(editingTransaction.tags?.[0] || '日常开支')
    }
  }, [editingTransaction])

  // Match accounts by name when editing and accounts are loaded
  useEffect(() => {
    if (editingTransaction && accountsData) {
      // Find source account by name
      const sourceMatch = accountsData.source_accounts?.find(
        acc => acc.name === editingTransaction.source_account
      )
      if (sourceMatch) {
        setSourceAccountId(sourceMatch.id)
      }
      // Find destination account by name
      const destMatch = accountsData.destination_accounts?.find(
        acc => acc.name === editingTransaction.destination_account
      )
      if (destMatch) {
        setDestinationAccountId(destMatch.id)
      }
    }
  }, [editingTransaction, accountsData])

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

  const resetForm = () => {
    setAmount('')
    setDescription('')
    setDate(getTodayISO())
    setCategoryName('')
    setTag('日常开支')
    setSourceAccountId('')
    setDestinationAccountId('')
    setType('expense')
  }

  const handleCancel = () => {
    resetForm()
    onCancelEdit?.()
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    if (!amount || !description || !sourceAccountId || !destinationAccountId) {
      return
    }

    try {
      if (isEditing && editingTransaction) {
        // Update existing transaction
        const result = await updateTransaction.mutateAsync({
          id: editingTransaction.id,
          type,
          amount: parseFloat(amount),
          description,
          date,
          source_account_id: parseInt(sourceAccountId, 10),
          destination_account_id: parseInt(destinationAccountId, 10),
          category_name: categoryName || null,
          tags: [tag],
        })

        if (result.success) {
          resetForm()
          onCancelEdit?.()
          onSuccess?.()
        }
      } else {
        // Create new transaction
        const result = await createTransaction.mutateAsync({
          type,
          amount: parseFloat(amount),
          description,
          date,
          source_account_id: parseInt(sourceAccountId, 10),
          destination_account_id: parseInt(destinationAccountId, 10),
          category_name: categoryName || null,
          tags: [tag],
        })

        if (result.success) {
          resetForm()
          onSuccess?.()
        }
      }
    } catch (error) {
      console.error('Failed to save transaction:', error)
    }
  }

  const isPending = createTransaction.isPending || updateTransaction.isPending

  const sourceAccounts = accountsData?.source_accounts || []
  const destAccounts = accountsData?.destination_accounts || []
  const categories = categoriesData?.categories || []

  // Show category field for expense and income, not for transfer
  const showCategory = type !== 'transfer'

  // Dynamic labels based on type
  const sourceLabel = type === 'income' ? 'Source' : 'From'
  const destLabel = type === 'income' ? 'To' : type === 'transfer' ? 'To' : 'Account'

  return (
    <div className={cn(
      'p-12 lg:p-20 min-h-screen flex flex-col justify-center relative overflow-hidden transition-colors duration-500',
      isEditing ? 'bg-zinc-900' : 'bg-white',
      className
    )}>
      {/* Background Noise Texture */}
      <div className="absolute inset-0 bg-noise opacity-50 pointer-events-none" />

      <form onSubmit={handleSubmit} className="max-w-xl w-full mx-auto space-y-20 relative z-10">
        
        {/* Header / Type Selector */}
        <div className="space-y-8 animate-slide-up" style={{ animationDelay: '0.1s' }}>
          <TransactionTypeSelector
            value={type}
            onChange={setType}
            disabled={isPending}
            darkMode={isEditing}
          />
        </div>

        {/* Amount Input - The Hero */}
        <div className="relative group animate-slide-up" style={{ animationDelay: '0.2s' }}>
          <input
            type="text"
            inputMode="decimal"
            value={amount}
            onChange={(e) => {
              // Only allow numbers and decimal point
              const val = e.target.value
              if (val === '' || /^\d*\.?\d*$/.test(val)) {
                setAmount(val)
              }
            }}
            placeholder="0.00"
            required
            autoFocus
            disabled={isPending}
            className={cn(
              'w-full py-4 text-8xl lg:text-9xl font-light tracking-tighter bg-transparent',
              'border-none focus:outline-none focus:ring-0',
              isEditing ? 'placeholder:text-zinc-800 text-white' : 'placeholder:text-zinc-100 text-zinc-900',
              'transition-colors duration-300',
              'disabled:opacity-50'
            )}
          />
          <span className={cn(
            "absolute top-4 -left-16 text-3xl font-light mt-6 select-none transition-colors",
            isEditing ? "text-zinc-700 group-hover:text-zinc-600" : "text-zinc-200 group-hover:text-zinc-300"
          )}>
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
              disabled={isPending}
              className={cn(
                "w-full text-3xl font-light border-b pb-4 focus:outline-none transition-all bg-transparent",
                isEditing 
                  ? "border-zinc-800 focus:border-white text-white placeholder:text-zinc-700" 
                  : "border-zinc-100 focus:border-zinc-900 text-zinc-900 placeholder:text-zinc-200"
              )}
            />
            <span className={cn(
              "absolute bottom-0 left-0 w-full h-px scale-x-0 group-focus-within:scale-x-100 transition-transform duration-500 origin-left",
              isEditing ? "bg-white" : "bg-zinc-900"
            )} />
          </div>

          {/* Date & Accounts Row */}
          <div className="grid grid-cols-2 gap-x-16 gap-y-16">
            
            {/* Date */}
            <div className="group relative">
              <label className={cn("block text-[10px] uppercase tracking-[0.2em] mb-4 transition-colors", isEditing ? "text-zinc-600 group-focus-within:text-white" : "text-zinc-400 group-focus-within:text-zinc-900")}>Date</label>
              <input
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                disabled={isPending}
                className={cn(
                  "w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent font-mono",
                  isEditing ? "border-zinc-800 focus:border-white text-white" : "border-zinc-100 focus:border-zinc-900 text-zinc-900"
                )}
              />
            </div>

            {/* Tag Selector */}
            <div className="group relative">
              <label className={cn("block text-[10px] uppercase tracking-[0.2em] mb-4 transition-colors", isEditing ? "text-zinc-600 group-focus-within:text-white" : "text-zinc-400 group-focus-within:text-zinc-900")}>Tag</label>
              <select
                value={tag}
                onChange={(e) => setTag(e.target.value)}
                disabled={isPending}
                className={cn(
                  "w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer",
                  isEditing ? "border-zinc-800 focus:border-white text-white" : "border-zinc-100 focus:border-zinc-900 text-zinc-900"
                )}
              >
                <option value="日常开支" className="text-zinc-900">日常开支</option>
                <option value="意外支出" className="text-zinc-900">意外支出</option>
                <option value="固定支出" className="text-zinc-900">固定支出</option>
              </select>
            </div>

            {/* Source Account */}
            <div className="group relative">
              <label className={cn("block text-[10px] uppercase tracking-[0.2em] mb-4 transition-colors", isEditing ? "text-zinc-600 group-focus-within:text-white" : "text-zinc-400 group-focus-within:text-zinc-900")}>{sourceLabel}</label>
              <select
                value={sourceAccountId}
                onChange={(e) => setSourceAccountId(e.target.value)}
                disabled={isPending || accountsLoading}
                className={cn(
                  "w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer",
                  isEditing ? "border-zinc-800 focus:border-white text-white" : "border-zinc-100 focus:border-zinc-900 text-zinc-900"
                )}
              >
                <option value="" disabled className="text-zinc-900">{accountsLoading ? 'Loading...' : 'Select'}</option>
                {sourceAccounts.map((acc) => (
                  <option key={acc.id} value={acc.id} className="text-zinc-900">
                    {acc.name}
                  </option>
                ))}
              </select>
            </div>

            {/* Destination Account */}
            <div className="group relative">
              <label className={cn("block text-[10px] uppercase tracking-[0.2em] mb-4 transition-colors", isEditing ? "text-zinc-600 group-focus-within:text-white" : "text-zinc-400 group-focus-within:text-zinc-900")}>{destLabel}</label>
              <select
                value={destinationAccountId}
                onChange={(e) => setDestinationAccountId(e.target.value)}
                disabled={isPending || accountsLoading}
                className={cn(
                  "w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer",
                  isEditing ? "border-zinc-800 focus:border-white text-white" : "border-zinc-100 focus:border-zinc-900 text-zinc-900"
                )}
              >
                <option value="" disabled className="text-zinc-900">{accountsLoading ? 'Loading...' : 'Select'}</option>
                {destAccounts.map((acc) => (
                  <option key={acc.id} value={acc.id} className="text-zinc-900">
                    {acc.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Category (Hidden for transfer to prevent layout shift) */}
          <div className={cn(
            "group relative transition-opacity duration-300",
            showCategory ? "opacity-100" : "opacity-0 pointer-events-none"
          )}>
            <label className={cn("block text-[10px] uppercase tracking-[0.2em] mb-4 transition-colors", isEditing ? "text-zinc-600 group-focus-within:text-white" : "text-zinc-400 group-focus-within:text-zinc-900")}>Category</label>
            <select
              value={categoryName}
              onChange={(e) => setCategoryName(e.target.value)}
              disabled={isPending || !showCategory}
              tabIndex={showCategory ? 0 : -1}
              className={cn(
                "w-full text-lg font-light border-b pb-2 focus:outline-none transition-colors bg-transparent appearance-none cursor-pointer",
                isEditing ? "border-zinc-800 focus:border-white text-white" : "border-zinc-100 focus:border-zinc-900 text-zinc-900"
              )}
            >
              <option value="" className="text-zinc-300">Uncategorized</option>
              {categories.map((cat) => (
                <option key={cat.id} value={cat.name} className="text-zinc-900">
                  {cat.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Action Bar */}
        <div className="pt-12 flex items-center justify-end gap-4 animate-slide-up" style={{ animationDelay: '0.4s' }}>
          {isEditing && (
            <button
              type="button"
              onClick={handleCancel}
              disabled={isPending}
              className="px-8 py-6 text-xs uppercase tracking-[0.2em] font-medium text-zinc-500 hover:text-white transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
          )}
          <Button
            type="submit"
            loading={isPending}
            disabled={!amount || !description || !sourceAccountId || !destinationAccountId}
            className={cn(
              "px-10 py-6 rounded-full text-xs uppercase tracking-[0.2em] font-medium transition-all duration-500",
              "hover:scale-105 active:scale-95 disabled:opacity-0 disabled:scale-90 disabled:translate-y-4",
              isEditing 
                ? "bg-white text-zinc-900 hover:bg-zinc-200" 
                : "bg-zinc-900 text-white hover:bg-black"
            )}
          >
            {isEditing ? 'Update' : 'Save'}
          </Button>
        </div>

        {/* Error Message */}
        {(createTransaction.isError || updateTransaction.isError) && (
          <p className="text-red-500 text-xs font-mono text-center animate-fade-in">
            {createTransaction.error?.message || updateTransaction.error?.message || 'Something went wrong'}
          </p>
        )}
      </form>
    </div>
  )
}
