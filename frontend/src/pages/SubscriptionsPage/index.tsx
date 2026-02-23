import {
  SubscriptionCard,
  SubscriptionForm,
  useDeleteSubscription,
  useRunAutoPost,
  useSubscriptions,
} from '@/components/subscriptions'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { useListLedgersLedgersGet, type LedgerResponse } from '@/shared/api'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { Plus, RefreshCw, Repeat } from 'lucide-react'
import { useState, useTransition } from 'react'

function getTodayISO(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

export function SubscriptionsPage() {
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<SubscriptionResponse | null>(null)
  const [activeOnly, setActiveOnly] = useState(false)
  const [, startTransition] = useTransition()

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items)
      ? ledgersRes.items
      : []
  const [selectedLedgerId, setSelectedLedgerId] = useState('')
  const effectiveLedgerId = selectedLedgerId || ledgers[0]?.id || ''

  const { data, isLoading } = useSubscriptions(effectiveLedgerId, activeOnly)
  const deleteSubscription = useDeleteSubscription()
  const runAutoPost = useRunAutoPost()

  const subscriptions = data?.items ?? []
  const totalMonthly = subscriptions
    .filter((s) => s.active)
    .reduce((sum, s) => {
      if (s.frequency === 'weekly') return sum + s.amount * 4.33
      if (s.frequency === 'yearly') return sum + s.amount / 12
      return sum + s.amount
    }, 0)

  const openCreate = () => {
    setEditing(null)
    setIsFormOpen(true)
  }

  const openEdit = (sub: SubscriptionResponse) => {
    setEditing(sub)
    setIsFormOpen(true)
  }

  const handleDelete = (sub: SubscriptionResponse) => {
    setDeleteTarget(sub)
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    try {
      await deleteSubscription.mutateAsync({
        id: deleteTarget.id,
        ledgerId: deleteTarget.ledger_id,
      })
    } catch (err) {
      console.error('Failed to delete:', err)
    } finally {
      setDeleteTarget(null)
    }
  }

  const handleAutoPost = async () => {
    if (!effectiveLedgerId) return
    try {
      await runAutoPost.mutateAsync({ ledger_id: effectiveLedgerId, as_of: getTodayISO() })
    } catch (err) {
      console.error('Auto post failed:', err)
    }
  }

  return (
    <div className="min-h-screen bg-white text-zinc-900 font-sans selection:bg-zinc-900 selection:text-white">
      <main className="pt-[120px] pb-24 px-8 lg:px-16 min-h-screen relative">
        <div className="fixed inset-0 bg-noise opacity-50 pointer-events-none z-0" />

        <div className="max-w-7xl mx-auto relative z-10">
          {/* Header */}
          <header className="mb-12 animate-slide-up">
            <div className="flex items-start justify-between mb-6 gap-6 flex-wrap">
              <h1 className="text-6xl lg:text-8xl font-light tracking-tighter text-zinc-900">
                Subscriptions
              </h1>
              <div className="flex items-center gap-3 shrink-0">
                <button
                  type="button"
                  onClick={handleAutoPost}
                  disabled={runAutoPost.isPending || !effectiveLedgerId}
                  className="group flex items-center gap-3 px-6 py-3.5 border border-zinc-200 rounded-full hover:border-zinc-900 transition-all duration-500 hover:bg-zinc-50 disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <RefreshCw
                    className={`w-4 h-4 text-zinc-400 group-hover:text-zinc-900 transition-colors ${runAutoPost.isPending ? 'animate-spin' : ''}`}
                  />
                  <span className="text-[10px] uppercase tracking-[0.2em] font-medium text-zinc-500 group-hover:text-zinc-900 transition-colors">
                    Run Auto Post
                  </span>
                </button>
                <button
                  type="button"
                  onClick={openCreate}
                  className="group flex items-center gap-3 px-8 py-4 border border-zinc-200 rounded-full hover:border-zinc-900 transition-all duration-500 hover:bg-zinc-50"
                >
                  <Plus className="w-5 h-5 text-zinc-400 group-hover:text-zinc-900 transition-colors" />
                  <span className="text-[10px] uppercase tracking-[0.2em] font-medium text-zinc-500 group-hover:text-zinc-900 transition-colors">
                    New
                  </span>
                </button>
              </div>
            </div>

            {/* Summary stats */}
            <div className="flex items-baseline gap-4 py-4">
              <span className="text-4xl lg:text-5xl font-light tracking-tighter text-zinc-900 tabular-nums">
                HK$ {totalMonthly.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
              </span>
              <span className="text-zinc-400 font-light tracking-tight text-lg">/ month est.</span>
            </div>

            {/* Controls */}
            <div className="flex items-center gap-4 flex-wrap pt-2">
              {ledgers.length > 1 && (
                <select
                  value={effectiveLedgerId}
                  onChange={(e) => startTransition(() => setSelectedLedgerId(e.target.value))}
                  className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-500 border border-zinc-200 rounded-full px-4 py-2 bg-transparent focus:outline-none focus:border-zinc-900 transition-colors cursor-pointer"
                >
                  {ledgers.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name}
                    </option>
                  ))}
                </select>
              )}
              <button
                type="button"
                onClick={() => startTransition(() => setActiveOnly((v) => !v))}
                className="focus:outline-none"
              >
                <Badge
                  variant={activeOnly ? 'default' : 'outline'}
                  className={
                    activeOnly
                      ? 'text-[10px] font-mono uppercase tracking-[0.2em] bg-zinc-900 text-white border-zinc-900 px-4 py-2 rounded-full cursor-pointer'
                      : 'text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-500 border-zinc-200 bg-transparent px-4 py-2 rounded-full cursor-pointer hover:border-zinc-900 transition-colors'
                  }
                >
                  {activeOnly ? 'Active only' : 'All'}
                </Badge>
              </button>
            </div>
          </header>

          <div className="w-full h-px bg-zinc-100 mb-12" />

          {/* Grid */}
          {isLoading ? (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {[1, 2, 3, 4, 5, 6].map((i) => (
                <Skeleton key={i} className="h-[160px] rounded-xl bg-zinc-50" />
              ))}
            </div>
          ) : subscriptions.length > 0 ? (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {subscriptions.map((sub, index) => (
                <SubscriptionCard
                  key={sub.id}
                  subscription={sub}
                  index={index}
                  onEdit={openEdit}
                  onDelete={handleDelete}
                />
              ))}
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center py-32 border border-dashed border-zinc-200 rounded-lg">
              <Repeat className="w-12 h-12 text-zinc-200 mb-6" />
              <p className="text-zinc-400 font-light text-lg mb-8">No subscriptions yet.</p>
              <button
                type="button"
                onClick={openCreate}
                className="text-xs uppercase tracking-[0.2em] border-b border-zinc-900 pb-1 hover:opacity-50 transition-opacity"
              >
                Add your first subscription
              </button>
            </div>
          )}
        </div>
      </main>

      {/* Create / Edit form — shadcn Dialog (controlled inside SubscriptionForm) */}
      <SubscriptionForm
        open={isFormOpen}
        editing={editing}
        defaultLedgerId={effectiveLedgerId}
        ledgers={ledgers}
        onClose={() => setIsFormOpen(false)}
      />

      {/* Delete confirmation — shadcn AlertDialog */}
      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
      >
        <AlertDialogContent className="bg-white border border-zinc-100 rounded-2xl shadow-2xl max-w-md">
          <AlertDialogHeader>
            <AlertDialogTitle className="text-xl font-light tracking-tight text-zinc-900">
              Delete subscription?
            </AlertDialogTitle>
            <AlertDialogDescription className="text-zinc-400 font-light text-sm">
              <span className="text-zinc-700">{deleteTarget?.name}</span> will be permanently
              removed.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter className="flex gap-3 mt-2">
            <AlertDialogCancel className="flex-1 py-3.5 border border-zinc-200 text-zinc-600 hover:border-zinc-900 hover:text-zinc-900 hover:bg-transparent rounded-full text-[10px] uppercase tracking-[0.2em] font-medium transition-all">
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={confirmDelete}
              disabled={deleteSubscription.isPending}
              className="flex-1 py-3.5 bg-zinc-900 hover:bg-black text-white rounded-full text-[10px] uppercase tracking-[0.2em] font-medium transition-all disabled:opacity-50"
            >
              {deleteSubscription.isPending ? 'Deleting…' : 'Delete'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
