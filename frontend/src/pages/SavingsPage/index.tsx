import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Plus, PiggyBank as PiggyIcon } from 'lucide-react'
import { GlobalNav } from '@/components/ui/GlobalNav'
import { PiggyBankCard, CreatePiggyBankForm, PiggyBankDetailModal, usePiggyBanks } from '@/components/savings'
import type { PiggyBank } from '@/components/savings'

export function SavingsPage() {
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  const [selectedPiggyBank, setSelectedPiggyBank] = useState<PiggyBank | null>(null)
  const { data, isLoading } = usePiggyBanks()
  
  const piggyBanks = data?.piggy_banks || []
  const totalSaved = piggyBanks.reduce((sum, pb) => sum + pb.current_amount, 0)
  const totalTarget = piggyBanks.reduce((sum, pb) => sum + (pb.target_amount || 0), 0)

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans selection:bg-zinc-900 selection:text-white">
      <GlobalNav />
      
      <main className="pt-[120px] pb-24 px-8 lg:px-16 min-h-screen relative">
        {/* Background Texture */}
        <div className="fixed inset-0 bg-noise opacity-50 pointer-events-none z-0" />

        <div className="max-w-7xl mx-auto relative z-10">
          
          {/* Header Section */}
          <header className="mb-12 animate-slide-up">
            <div className="flex items-center justify-between mb-6">
              <h1 className="text-6xl lg:text-8xl font-light tracking-tighter text-zinc-900">
                Savings
              </h1>
              <button
                onClick={() => setIsCreateOpen(true)}
                className="group flex items-center gap-4 px-8 py-4 border border-zinc-200 rounded-full hover:border-zinc-900 transition-all duration-500 hover:bg-zinc-50 shrink-0"
              >
                <Plus className="w-5 h-5 text-zinc-400 group-hover:text-zinc-900 transition-colors" />
                <span className="text-[10px] uppercase tracking-[0.2em] font-medium text-zinc-500 group-hover:text-zinc-900 transition-colors">
                  New Goal
                </span>
              </button>
            </div>

            <div className="flex items-baseline gap-4 py-5">
              <span className="text-4xl lg:text-5xl font-light tracking-tighter text-zinc-900">
                HK$ {totalSaved.toLocaleString()}
              </span>
              {totalTarget > 0 && (
                <span className="text-zinc-300 font-light tracking-tight text-2xl lg:text-3xl">
                  / {totalTarget.toLocaleString()}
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
                  <PiggyBankCard 
                    piggyBank={pb} 
                    onClick={() => setSelectedPiggyBank(pb)}
                  />
                </motion.div>
              ))}
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center py-32 border border-dashed border-zinc-200 rounded-lg">
              <PiggyIcon className="w-12 h-12 text-zinc-200 mb-6" />
              <p className="text-zinc-400 font-light text-lg mb-8">No savings goals yet.</p>
              <button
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
            onClose={() => setSelectedPiggyBank(null)}
          />
        )}
      </AnimatePresence>
    </div>
  )
}
