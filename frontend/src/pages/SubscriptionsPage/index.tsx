import {
  SubscriptionCard,
  SubscriptionForm,
  useDeleteSubscription,
  useRunAutoPost,
  useSubscriptions,
} from '@/components/subscriptions'
import { Button } from '@/components/ui/Button'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
} from '@/components/ui/alert-dialog'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Loader2 } from 'lucide-react'
import { useState, useTransition } from 'react'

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
  const { data, isLoading, isError } = useSubscriptions(activeOnly)
  const deleteSubscription = useDeleteSubscription()
  const runAutoPost = useRunAutoPost()

  const subscriptions = data?.items ?? []

  const totalMonthly = subscriptions
    .filter((subscription) => subscription.active)
    .reduce((sum, subscription) => {
      if (subscription.frequency === 'weekly') return sum + subscription.amount * 4.33
      if (subscription.frequency === 'quarterly') return sum + subscription.amount / 3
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
      })
      setDeleteTarget(null)
    } catch {
      setActionError('Delete failed. Please try again.')
    }
  }

  const handleAutoPost = async () => {
    try {
      setActionError(null)
      await runAutoPost.mutateAsync({
        as_of: getTodayISO(),
      })
    } catch {
      setActionError('Auto-post failed. Please try again.')
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-background font-sans text-[16px] font-normal tracking-[-0.01em] text-foreground selection:bg-primary selection:text-primary-foreground">
      <main className="px-8 pb-24 pt-12 lg:px-16 lg:pt-20">
        <div className="mx-auto flex max-w-7xl flex-col gap-16">
          <motion.header
            initial={reduceMotion ? undefined : { opacity: 0, y: 18 }}
            animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
            transition={reduceMotion ? { duration: 0 } : { duration: 0.45, ease: 'easeOut' }}
            className="flex flex-col gap-12"
          >
            <div className="flex flex-wrap items-start justify-between gap-6">
              <div className="flex max-w-3xl flex-col gap-4">
                <h1 className="text-5xl font-semibold tracking-tight text-foreground lg:text-7xl">
                  Subscriptions
                </h1>
                <p className="text-base text-muted-foreground">
                  Recurring expenses at a glance, with manual auto-post and quick editing.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  onClick={handleAutoPost}
                  disabled={runAutoPost.isPending}
                  aria-busy={runAutoPost.isPending}
                >
                  {runAutoPost.isPending ? (
                    <>
                      <Loader2 data-icon="inline-start" className="animate-spin" />
                      Running…
                    </>
                  ) : (
                    'Run Auto Post'
                  )}
                </Button>
                <Button type="button" onClick={openCreate}>
                  New Subscription
                </Button>
              </div>
            </div>

            <div className="flex flex-wrap items-end justify-between gap-8">
              <div className="flex flex-col gap-2">
                <p className="text-xs uppercase tracking-wide text-muted-foreground">
                  Monthly estimate
                </p>
                <p className="text-4xl font-semibold tracking-tight text-foreground tabular-nums lg:text-5xl">
                  HK$ {totalMonthly.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
                </p>
                <p className="text-xs text-muted-foreground">
                  Active subscriptions · mixed currencies at face value
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant={activeOnly ? 'default' : 'ghost'}
                  onClick={() => startTransition(() => setActiveOnly((value) => !value))}
                >
                  {activeOnly ? 'Active only' : 'All subscriptions'}
                </Button>
              </div>
            </div>

            <Separator />

            {(actionError || isError) && (
              <Alert variant="destructive">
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
                className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-3"
              >
                {[1, 2, 3, 4, 5, 6].map((index) => (
                  <div key={index} className="rounded-xl bg-muted/30 px-5 py-5">
                    <Skeleton className="mb-3 h-4 w-1/3" />
                    <Skeleton className="mb-4 h-5 w-2/5" />
                    <Skeleton className="h-3 w-1/2" />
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
                className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-3"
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
                className="flex flex-col items-center gap-4 py-24 text-center"
              >
                <p className="text-xl font-medium">No subscriptions yet</p>
                <p className="max-w-md text-sm text-muted-foreground">
                  Create your first recurring expense and keep monthly commitments under control.
                </p>
                <Button type="button" onClick={openCreate}>
                  Add Subscription
                </Button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </main>

      <SubscriptionForm open={isFormOpen} editing={editing} onClose={() => setIsFormOpen(false)} />

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
      >
        <AlertDialogContent className="max-w-md border-0 shadow-xl sm:max-w-md">
          <div className="flex flex-col gap-3">
            <h2 className="text-xl font-semibold tracking-tight">Delete subscription?</h2>
            <AlertDialogDescription>
              <span className="font-medium text-foreground">{deleteTarget?.name}</span> will be
              permanently removed.
            </AlertDialogDescription>
            <p className="text-xs text-muted-foreground">This action cannot be undone.</p>
          </div>
          <div className="flex justify-end gap-2">
            <AlertDialogCancel asChild>
              <Button variant="ghost" size="sm">
                Cancel
              </Button>
            </AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                variant="destructive"
                size="sm"
                onClick={confirmDelete}
                disabled={deleteSubscription.isPending}
                aria-busy={deleteSubscription.isPending}
              >
                {deleteSubscription.isPending ? (
                  <>
                    <Loader2 data-icon="inline-start" className="animate-spin" />
                    Deleting…
                  </>
                ) : (
                  'Delete'
                )}
              </Button>
            </AlertDialogAction>
          </div>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
