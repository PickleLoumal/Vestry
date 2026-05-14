import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  CreatePiggyBankForm,
  PiggyBankCard,
  PiggyBankDetailModal,
  usePiggyBanks,
} from '@/components/savings'
import type { PiggyBank } from '@/components/savings'
import { formatCurrency } from '@/lib/utils'
import { AnimatePresence, motion } from 'framer-motion'
import { PiggyBank as PiggyIcon } from 'lucide-react'
import { useState } from 'react'

export function SavingsPage() {
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  const [selectedPiggyBank, setSelectedPiggyBank] = useState<PiggyBank | null>(null)
  const { data, isLoading } = usePiggyBanks()

  const piggyBanks = data?.piggy_banks || []
  const reportingCurrency = data?.reporting_currency ?? 'HKD'
  const totalSaved =
    data?.total_current_reporting ?? piggyBanks.reduce((sum, pb) => sum + pb.current_amount, 0)
  const totalTarget =
    data?.total_target_reporting ?? piggyBanks.reduce((sum, pb) => sum + (pb.target_amount || 0), 0)

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Savings' }]}
        actions={
          <button
            type="button"
            onClick={() => setIsCreateOpen(true)}
            className="rounded-md px-2 py-1 text-[13px] font-medium tracking-[-0.08px] text-zinc-700 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
          >
            New Goal
          </button>
        }
      />
      <main className="relative min-h-0 flex-1 overflow-y-auto px-8 pb-24 pt-10 lg:px-16 lg:pt-12">
        {/* Background Texture */}
        <div className="fixed inset-0 bg-noise opacity-50 pointer-events-none z-0" />

        <div className="max-w-7xl mx-auto relative z-10">
          {/* Header Section */}
          <header className="mb-12 animate-slide-up">
            <div className="flex items-baseline gap-4 py-5">
              <span className="text-4xl lg:text-5xl font-light tracking-tighter text-zinc-900">
                {formatCurrency(totalSaved, reportingCurrency)}
              </span>
              {totalTarget > 0 && (
                <span className="text-zinc-300 font-light tracking-tight text-2xl lg:text-3xl">
                  / {formatCurrency(totalTarget, reportingCurrency)}
                </span>
              )}
            </div>
          </header>

          {/* Divider */}
          <div className="w-full h-px bg-zinc-100 mb-12" />

          {/* Grid */}
          {isLoading ? (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
              {[1, 2, 3].map((i) => (
                <div key={i} className="h-[300px] bg-zinc-50 animate-pulse rounded-sm" />
              ))}
            </div>
          ) : piggyBanks.length > 0 ? (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
              {piggyBanks.map((pb, index) => (
                <motion.div
                  key={pb.id}
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: index * 0.1 }}
                >
                  <PiggyBankCard piggyBank={pb} onClick={() => setSelectedPiggyBank(pb)} />
                </motion.div>
              ))}
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center py-32 border border-dashed border-zinc-200 rounded-lg">
              <PiggyIcon className="w-12 h-12 text-zinc-200 mb-6" />
              <p className="text-zinc-400 font-light text-lg mb-8">No savings goals yet.</p>
              <button
                type="button"
                onClick={() => setIsCreateOpen(true)}
                className="text-xs uppercase tracking-[0.2em] border-b border-zinc-900 pb-1 hover:opacity-50 transition-opacity"
              >
                Create your first goal
              </button>
            </div>
          )}
        </div>
      </main>

      {/* Slide-over Panel for Creation */}
      <AnimatePresence>
        {isCreateOpen && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setIsCreateOpen(false)}
              className="fixed inset-0 bg-white/80 backdrop-blur-sm z-40"
            />
            <motion.div
              initial={{ opacity: 0, scale: 0.95, y: 20 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.95, y: 20 }}
              transition={{ type: 'spring', damping: 25, stiffness: 300 }}
              className="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-2xl bg-white shadow-2xl z-50 p-12 rounded-2xl border border-zinc-100 max-h-[90vh] overflow-y-auto"
            >
              <CreatePiggyBankForm
                existingGoals={piggyBanks}
                onClose={() => setIsCreateOpen(false)}
                onSuccess={() => {
                  // Optional: Show toast
                }}
              />
            </motion.div>
          </>
        )}
      </AnimatePresence>

      {/* Detail Modal */}
      <AnimatePresence>
        {selectedPiggyBank && (
          <PiggyBankDetailModal
            piggyBank={selectedPiggyBank}
            allPiggyBanks={piggyBanks}
            onClose={() => setSelectedPiggyBank(null)}
          />
        )}
      </AnimatePresence>
    </div>
  )
}
