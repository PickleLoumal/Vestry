import {
  SubscriptionCard,
  SubscriptionForm,
  useDeleteSubscription,
  useRunAutoPost,
  useSubscriptions,
} from '@/components/subscriptions'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/Card'
import { Combobox } from '@/components/ui/Combobox'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
} from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { type LedgerResponse, useListLedgersLedgersGet } from '@/shared/api'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useMemo, useState, useTransition } from 'react'

function getTodayISO(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

export function SubscriptionsPage() {
  const reduceMotion = useReducedMotion()
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [editing, setEditing] = useState<SubscriptionResponse | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<SubscriptionResponse | null>(null)
  const [activeOnly, setActiveOnly] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [, startTransition] = useTransition()

  const { data: ledgersRes } = useListLedgersLedgersGet()
  const ledgers: LedgerResponse[] =
    ledgersRes && 'items' in ledgersRes && Array.isArray(ledgersRes.items) ? ledgersRes.items : []

  const ledgerOptions = useMemo(
    () => ledgers.map((ledger) => ({ value: ledger.id, label: ledger.name })),
    [ledgers]
  )

  const [selectedLedgerId, setSelectedLedgerId] = useState('')
  const effectiveLedgerId = selectedLedgerId || ledgers[0]?.id || ''

  const { data, isLoading, isError } = useSubscriptions(effectiveLedgerId, activeOnly)
  const deleteSubscription = useDeleteSubscription()
  const runAutoPost = useRunAutoPost()

  const subscriptions = data?.items ?? []

  const totalMonthly = subscriptions
    .filter((subscription) => subscription.active)
    .reduce((sum, subscription) => {
      if (subscription.frequency === 'weekly') return sum + subscription.amount * 4.33
      if (subscription.frequency === 'yearly') return sum + subscription.amount / 12
      return sum + subscription.amount
    }, 0)

  const openCreate = () => {
    setActionError(null)
    setEditing(null)
    setIsFormOpen(true)
  }

  const openEdit = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setEditing(subscription)
    setIsFormOpen(true)
  }

  const handleDelete = (subscription: SubscriptionResponse) => {
    setActionError(null)
    setDeleteTarget(subscription)
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return

    try {
      await deleteSubscription.mutateAsync({
        id: deleteTarget.id,
        ledgerId: deleteTarget.ledger_id,
      })
      setDeleteTarget(null)
    } catch {
      setActionError('Delete failed. Please try again.')
    }
  }

  const handleAutoPost = async () => {
    if (!effectiveLedgerId) return

    try {
      setActionError(null)
      await runAutoPost.mutateAsync({
        ledger_id: effectiveLedgerId,
        as_of: getTodayISO(),
      })
    } catch {
      setActionError('Auto-post failed. Please try again.')
    }
  }

  return (
    <div className="min-h-screen bg-white pt-[54px] font-sans text-[16px] font-normal tracking-[-0.01em] text-zinc-900 selection:bg-zinc-900 selection:text-white">
      <main className="px-8 pb-24 pt-12 lg:px-16 lg:pt-20">
        <div className="mx-auto max-w-7xl space-y-20">
          <motion.header
            initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
            animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
            transition={reduceMotion ? { duration: 0 } : { duration: 0.45, ease: 'easeOut' }}
            className="space-y-14"
          >
            <div className="flex flex-wrap items-start justify-between gap-6">
              <div className="max-w-3xl space-y-4">
                <h1 className="text-5xl font-semibold tracking-tight text-zinc-900 lg:text-7xl">
                  Subscriptions
                </h1>
                <p className="text-base text-zinc-500">
                  Recurring expenses at a glance, with manual auto-post and quick editing.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  onClick={handleAutoPost}
                  disabled={runAutoPost.isPending || !effectiveLedgerId}
                  className="h-9 px-3 shadow-none"
                >
                  Run Auto Post
                </Button>
                <Button type="button" onClick={openCreate} className="h-9 px-3 shadow-none">
                  New Subscription
                </Button>
              </div>
            </div>

            <div className="flex flex-wrap items-end justify-between gap-8 pt-8">
              <div className="space-y-3">
                <p className="text-sm text-zinc-500">Estimated monthly total (active only)</p>
                <p className="text-4xl font-semibold tracking-tight text-zinc-900 tabular-nums lg:text-5xl">
                  HK$ {totalMonthly.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {ledgerOptions.length > 1 && (
                  <div className="w-[250px]">
                    <Combobox
                      value={effectiveLedgerId || undefined}
                      onValueChange={(value) => startTransition(() => setSelectedLedgerId(value))}
                      options={ledgerOptions}
                      placeholder="Select ledger"
                      searchPlaceholder="Search ledgers"
                      emptyText="No ledger found"
                      triggerClassName="border-0 bg-white shadow-none hover:bg-white"
                    />
                  </div>
                )}

                <Button
                  type="button"
                  variant={activeOnly ? 'default' : 'ghost'}
                  onClick={() => startTransition(() => setActiveOnly((value) => !value))}
                  className={activeOnly ? 'h-9 px-3 shadow-none' : 'h-9 px-3 shadow-none'}
                >
                  {activeOnly ? 'Active only' : 'All subscriptions'}
                </Button>
              </div>
            </div>

            <Separator className="bg-zinc-200" />

            {(actionError || isError) && (
              <Alert variant="destructive" className="border-red-200 bg-red-50 text-red-700">
                <AlertTitle>Request failed</AlertTitle>
                <AlertDescription>
                  {actionError ?? 'Failed to load subscriptions. Please refresh and retry.'}
                </AlertDescription>
              </Alert>
            )}
          </motion.header>

          <AnimatePresence mode="wait">
            {isLoading ? (
              <motion.div
                key="loading"
                initial={reduceMotion ? undefined : { opacity: 0 }}
                animate={reduceMotion ? undefined : { opacity: 1 }}
                exit={reduceMotion ? undefined : { opacity: 0 }}
                className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3"
              >
                {[1, 2, 3, 4, 5, 6].map((index) => (
                  <div key={index} className="rounded-2xl bg-white p-7">
                    <Skeleton className="mb-3 h-5 w-1/2 bg-zinc-100" />
                    <Skeleton className="mb-5 h-10 w-2/3 bg-zinc-100" />
                    <Skeleton className="h-4 w-full bg-zinc-100" />
                  </div>
                ))}
              </motion.div>
            ) : subscriptions.length > 0 ? (
              <motion.div
                key="list"
                layout
                initial={reduceMotion ? undefined : { opacity: 0, y: 12 }}
                animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                transition={reduceMotion ? { duration: 0 } : { duration: 0.28 }}
                className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3"
              >
                {subscriptions.map((subscription, index) => (
                  <SubscriptionCard
                    key={subscription.id}
                    subscription={subscription}
                    index={index}
                    onEdit={openEdit}
                    onDelete={handleDelete}
                  />
                ))}
              </motion.div>
            ) : (
              <motion.div
                key="empty"
                initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
                animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
                exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
                className="flex flex-col items-center gap-4 rounded-2xl bg-white py-20 text-center"
              >
                <p className="text-xl font-medium text-zinc-800">No subscriptions yet</p>
                <p className="max-w-md text-sm text-zinc-500">
                  Create your first recurring expense and keep monthly commitments under control.
                </p>
                <Button type="button" onClick={openCreate} className="shadow-none">
                  Add Subscription
                </Button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </main>

      <SubscriptionForm
        open={isFormOpen}
        editing={editing}
        defaultLedgerId={effectiveLedgerId}
        ledgers={ledgers}
        onClose={() => setIsFormOpen(false)}
      />

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
      >
        <AlertDialogContent className="max-w-md border-0 bg-transparent p-0 shadow-none">
          <Card className="bg-white shadow-none">
            <CardHeader className="space-y-3">
              <CardTitle className="text-2xl font-semibold tracking-tight text-zinc-900">
                Delete subscription?
              </CardTitle>
              <AlertDialogDescription className="text-zinc-500">
                <span className="font-medium text-zinc-900">{deleteTarget?.name}</span> will be
                permanently removed.
              </AlertDialogDescription>
            </CardHeader>
            <CardContent className="pt-0">
              <Badge variant="secondary" className="border-0 bg-white text-zinc-600">
                This action cannot be undone.
              </Badge>
            </CardContent>
            <CardFooter className="justify-end gap-2">
              <AlertDialogCancel asChild>
                <Button variant="ghost" size="sm" className="shadow-none">
                  Cancel
                </Button>
              </AlertDialogCancel>
              <AlertDialogAction asChild>
                <Button
                  size="sm"
                  onClick={confirmDelete}
                  disabled={deleteSubscription.isPending}
                  className="bg-red-600 text-white shadow-none hover:bg-red-700"
                >
                  {deleteSubscription.isPending ? 'Deleting...' : 'Delete'}
                </Button>
              </AlertDialogAction>
            </CardFooter>
          </Card>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
