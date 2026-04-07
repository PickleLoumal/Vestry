import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'
import { AnimatePresence, motion } from 'framer-motion'
import { Minus, Plus, Target } from 'lucide-react'
import { useState } from 'react'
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

  const addMoney = useAddMoney()
  const removeMoney = useRemoveMoney()

  const percentage = piggyBank.percentage || 0
  const isComplete = percentage >= 100

  const handleAction = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!amount) return

    const val = Number.parseFloat(amount)
    if (isNaN(val) || val <= 0) return

    try {
      if (actionMode === 'add') {
        await addMoney.mutateAsync({ id: piggyBank.id, amount: val })
      } else {
        await removeMoney.mutateAsync({ id: piggyBank.id, amount: val })
      }
      setActionMode(null)
      setAmount('')
    } catch (error) {
      console.error('Failed to update money:', error)
    }
  }

  const handleCardClick = (e: React.MouseEvent) => {
    // Don't trigger if clicking on action buttons or form
    if ((e.target as HTMLElement).closest('button, form, input')) return
    onClick?.()
  }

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
      onMouseLeave={() => {
        setIsHovered(false)
        if (!amount) setActionMode(null)
      }}
    >
      {/* Background Progress Fill (Subtle) */}
      <div
        className="absolute bottom-0 left-0 h-1 bg-zinc-900 transition-all duration-1000 ease-out z-0"
        style={{ width: `${Math.min(percentage, 100)}%` }}
      />

      {/* Main Content Section */}
      <div className="p-8 pb-6 relative z-10 bg-white">
        {/* Header */}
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

        {/* Center: Amount Display or Action Form */}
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
                    disabled={addMoney.isPending || removeMoney.isPending}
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
                  <span className="text-4xl font-light tracking-tighter text-zinc-900">
                    {piggyBank.current_amount.toLocaleString()}
                  </span>
                </div>
                {piggyBank.target_amount && (
                  <div className="mt-2 text-[10px] text-zinc-400 font-mono tracking-wide flex items-center gap-2">
                    <Target className="w-3 h-3" />
                    <span>Goal: {piggyBank.target_amount.toLocaleString()}</span>
                    <span className="w-px h-3 bg-zinc-200" />
                    <span>{percentage.toFixed(1)}%</span>
                  </div>
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      {/* Drawer Actions - Slides down on hover */}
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
