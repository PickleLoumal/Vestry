import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'
import { AnimatePresence, motion } from 'framer-motion'
import { Minus, Plus, Target } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useAddMoney, useRemoveMoney } from './api'
import { piggyFundingAccountsLabel, type PiggyBank } from './types'

interface PiggyBankCardProps {
  piggyBank: PiggyBank
  onClick?: () => void
}

export function PiggyBankCard({ piggyBank, onClick }: PiggyBankCardProps) {
  const [isHovered, setIsHovered] = useState(false)
  const [actionMode, setActionMode] = useState<'add' | 'remove' | null>(null)
  const [amount, setAmount] = useState('')
  const [addFromId, setAddFromId] = useState('')
  const [addToId, setAddToId] = useState('')
  const [removeFromId, setRemoveFromId] = useState('')
  const [removeToId, setRemoveToId] = useState('')

  const { data: accountsData, isLoading: accountsLoading } = useAccountsForType('transfer')
  const addMoney = useAddMoney()
  const removeMoney = useRemoveMoney()

  const linkedAccounts = useMemo(() => {
    if (piggyBank.linked_accounts?.length) return piggyBank.linked_accounts
    if (piggyBank.account_id) {
      return [{ id: piggyBank.account_id, name: piggyBank.account_name }]
    }
    return []
  }, [piggyBank])

  const sameCurrencyAssets = useMemo(() => {
    const src = accountsData?.source_accounts ?? []
    return src.filter((a) => a.currency_code === piggyBank.currency_code)
  }, [accountsData, piggyBank.currency_code])

  useEffect(() => {
    if (!actionMode) return
    if (linkedAccounts.length === 0 || sameCurrencyAssets.length === 0) return
    if (actionMode === 'add') {
      const to = linkedAccounts[0].id
      setAddToId(to)
      setAddFromId(sameCurrencyAssets.find((a) => a.id !== to)?.id ?? '')
    } else {
      const from = linkedAccounts[0].id
      setRemoveFromId(from)
      setRemoveToId(sameCurrencyAssets.find((a) => a.id !== from)?.id ?? '')
    }
  }, [actionMode, piggyBank.id, linkedAccounts, sameCurrencyAssets])

  const percentage = piggyBank.percentage || 0
  const isComplete = percentage >= 100

  const transferReady = sameCurrencyAssets.length > 0 && linkedAccounts.length > 0
  const addValid =
    Boolean(addFromId && addToId && addFromId !== addToId && transferReady)
  const removeValid =
    Boolean(removeFromId && removeToId && removeFromId !== removeToId && transferReady)

  const handleAction = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!amount) return

    const val = Number.parseFloat(amount)
    if (Number.isNaN(val) || val <= 0) return

    try {
      if (actionMode === 'add') {
        if (!addValid) return
        await addMoney.mutateAsync({
          id: piggyBank.id,
          amount: val,
          from_account_id: addFromId,
          to_account_id: addToId,
        })
      } else if (actionMode === 'remove') {
        if (!removeValid) return
        await removeMoney.mutateAsync({
          id: piggyBank.id,
          amount: val,
          from_account_id: removeFromId,
          to_account_id: removeToId,
        })
      }
      setActionMode(null)
      setAmount('')
    } catch (error) {
      console.error('Failed to update money:', error)
    }
  }

  const handleCardClick = (e: React.MouseEvent) => {
    if ((e.target as HTMLElement).closest('button, form, input')) return
    onClick?.()
  }

  const picksDisabled = accountsLoading || !transferReady

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn(
        'group relative bg-white border border-zinc-100 hover:shadow-[0_20px_40px_-15px_rgba(0,0,0,0.05)] transition-all duration-500 overflow-hidden rounded-xl',
        onClick && 'cursor-pointer'
      )}
      onClick={handleCardClick}
      onMouseEnter={() => setIsHovered(true)}
      onMouseMove={() => !isHovered && setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      <div
        className="absolute bottom-0 left-0 h-1 bg-zinc-900 transition-all duration-1000 ease-out z-0"
        style={{ width: `${Math.min(percentage, 100)}%` }}
      />

      <div className="p-8 pb-6 relative z-10 bg-white">
        <div>
          <div className="flex justify-between items-start mb-2">
            <h3 className="text-xl font-light tracking-tight text-zinc-900 leading-tight">
              {piggyBank.name}
            </h3>
            {isComplete && (
              <span className="text-[10px] uppercase tracking-widest bg-zinc-100 px-2 py-1 rounded-full text-zinc-500">
                Completed
              </span>
            )}
          </div>

          <div className="text-[10px] text-zinc-400 font-mono tracking-wide">
            {piggyFundingAccountsLabel(piggyBank)}
          </div>
        </div>

        <div className="py-6 min-h-[120px] flex items-center">
          <AnimatePresence mode="wait">
            {actionMode ? (
              <motion.form
                key="action-form"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -10 }}
                onSubmit={handleAction}
                className="w-full space-y-4"
              >
                {!transferReady && !accountsLoading && (
                  <p className="text-xs text-zinc-500">
                    Link at least one account (same currency as the goal) to move funds.
                  </p>
                )}
                {actionMode === 'add' && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label htmlFor={`add-from-${piggyBank.id}`} className="text-xs text-zinc-500">
                        From
                      </label>
                      <Select
                        value={addFromId || undefined}
                        onValueChange={(v) => {
                          setAddFromId(v)
                          if (addToId === v) {
                            setAddToId(linkedAccounts.find((l) => l.id !== v)?.id ?? addToId)
                          }
                        }}
                        disabled={picksDisabled}
                      >
                        <SelectTrigger id={`add-from-${piggyBank.id}`} className="w-full">
                          <SelectValue placeholder="Source account" />
                        </SelectTrigger>
                        <SelectContent>
                          {sameCurrencyAssets.map((a) => (
                            <SelectItem key={a.id} value={a.id}>
                              {a.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <label htmlFor={`add-to-${piggyBank.id}`} className="text-xs text-zinc-500">
                        Into goal account
                      </label>
                      <Select
                        value={addToId || undefined}
                        onValueChange={(v) => {
                          setAddToId(v)
                          if (addFromId === v) {
                            setAddFromId(
                              sameCurrencyAssets.find((a) => a.id !== v)?.id ?? addFromId
                            )
                          }
                        }}
                        disabled={picksDisabled}
                      >
                        <SelectTrigger id={`add-to-${piggyBank.id}`} className="w-full">
                          <SelectValue placeholder="Linked account" />
                        </SelectTrigger>
                        <SelectContent>
                          {linkedAccounts.map((a) => (
                            <SelectItem key={a.id} value={a.id}>
                              {a.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                )}
                {actionMode === 'remove' && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label htmlFor={`rm-from-${piggyBank.id}`} className="text-xs text-zinc-500">
                        From goal account
                      </label>
                      <Select
                        value={removeFromId || undefined}
                        onValueChange={(v) => {
                          setRemoveFromId(v)
                          if (removeToId === v) {
                            setRemoveToId(
                              sameCurrencyAssets.find((a) => a.id !== v)?.id ?? removeToId
                            )
                          }
                        }}
                        disabled={picksDisabled}
                      >
                        <SelectTrigger id={`rm-from-${piggyBank.id}`} className="w-full">
                          <SelectValue placeholder="Linked account" />
                        </SelectTrigger>
                        <SelectContent>
                          {linkedAccounts.map((a) => (
                            <SelectItem key={a.id} value={a.id}>
                              {a.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <label htmlFor={`rm-to-${piggyBank.id}`} className="text-xs text-zinc-500">
                        To
                      </label>
                      <Select
                        value={removeToId || undefined}
                        onValueChange={(v) => {
                          setRemoveToId(v)
                          if (removeFromId === v) {
                            setRemoveFromId(linkedAccounts.find((l) => l.id !== v)?.id ?? removeFromId)
                          }
                        }}
                        disabled={picksDisabled}
                      >
                        <SelectTrigger id={`rm-to-${piggyBank.id}`} className="w-full">
                          <SelectValue placeholder="Destination" />
                        </SelectTrigger>
                        <SelectContent>
                          {sameCurrencyAssets.map((a) => (
                            <SelectItem key={a.id} value={a.id}>
                              {a.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                )}
                <div className="relative">
                  <span className="absolute left-0 top-1/2 -translate-y-1/2 text-xl font-light text-zinc-400">
                    {piggyBank.currency_code === 'HKD' ? 'HK$' : piggyBank.currency_code}
                  </span>
                  <input
                    autoFocus
                    type="text"
                    inputMode="decimal"
                    value={amount}
                    onChange={(e) => setAmount(e.target.value.replace(/[^0-9.]/g, ''))}
                    placeholder="0.00"
                    className="w-full bg-transparent text-4xl font-light tracking-tight text-zinc-900 pl-12 focus:outline-none placeholder:text-zinc-200"
                  />
                </div>
                <div className="flex gap-2">
                  <Button
                    type="submit"
                    className="w-full bg-zinc-900 text-white hover:bg-black"
                    disabled={
                      addMoney.isPending ||
                      removeMoney.isPending ||
                      (actionMode === 'add' ? !addValid : !removeValid)
                    }
                    aria-busy={addMoney.isPending || removeMoney.isPending}
                  >
                    {addMoney.isPending || removeMoney.isPending ? (
                      <>
                        <Spinner data-icon="inline-start" className="text-white" />
                        Confirm
                      </>
                    ) : (
                      'Confirm'
                    )}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setActionMode(null)}
                    className="text-zinc-400 hover:text-zinc-900"
                  >
                    Cancel
                  </Button>
                </div>
              </motion.form>
            ) : (
              <motion.div
                key="amount-display"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="w-full"
              >
                <div className="flex items-baseline gap-1 h-[72px]">
                  <span className="text-[10px] font-mono text-zinc-400 tracking-tight translate-y-[-8px]">
                    {piggyBank.currency_code === 'HKD' ? 'HK$' : piggyBank.currency_code}
                  </span>
                  <span className="text-4xl font-light tracking-tighter text-zinc-900 tabular-nums">
                    {piggyBank.current_amount.toLocaleString()}
                  </span>
                </div>
                {piggyBank.target_amount && (
                  <div className="mt-2 text-[10px] text-zinc-400 font-mono tracking-wide flex items-center gap-2">
                    <Target className="w-3 h-3" />
                    <span>Goal: {piggyBank.target_amount.toLocaleString()}</span>
                    <span className="w-px h-3 bg-zinc-200" />
                    <span className="tabular-nums">{percentage.toFixed(1)}%</span>
                  </div>
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      <motion.div
        initial={{ height: 0, opacity: 0 }}
        animate={{
          height: isHovered || actionMode ? 'auto' : 0,
          opacity: isHovered || actionMode ? 1 : 0,
        }}
        transition={{ duration: 0.3, ease: 'easeInOut' }}
        className="bg-zinc-50 border-t border-zinc-100 overflow-hidden relative z-0"
      >
        <div className="p-4 flex gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => setActionMode('add')}
            disabled={!!actionMode}
            className={cn(
              'group flex h-auto flex-1 items-center justify-center gap-2 rounded-md border-zinc-200 bg-white py-3 hover:bg-white',
              actionMode === 'add' && 'border-zinc-900 bg-zinc-50'
            )}
          >
            <Plus
              data-icon="inline-start"
              className="h-4 w-4 text-zinc-400 transition-colors group-hover:text-zinc-900"
            />
            <span className="text-[10px] font-medium uppercase tracking-[0.2em] text-zinc-400 transition-colors group-hover:text-zinc-900">
              Add
            </span>
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => setActionMode('remove')}
            disabled={!!actionMode}
            className={cn(
              'group flex h-auto flex-1 items-center justify-center gap-2 rounded-md border-zinc-200 bg-white py-3 hover:border-red-200 hover:bg-red-50',
              actionMode === 'remove' && 'border-red-200 bg-red-50'
            )}
          >
            <Minus
              data-icon="inline-start"
              className="h-4 w-4 text-zinc-400 transition-colors group-hover:text-red-600"
            />
            <span className="text-[10px] font-medium uppercase tracking-[0.2em] text-zinc-400 transition-colors group-hover:text-red-600">
              Withdraw
            </span>
          </Button>
        </div>
      </motion.div>
    </motion.div>
  )
}
