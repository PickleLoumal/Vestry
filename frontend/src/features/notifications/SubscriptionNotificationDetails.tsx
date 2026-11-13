import { SubscriptionPaymentHistory } from './SubscriptionPaymentHistory'
import { Button } from '@/components/ui/Button'
import { useNavigate } from 'react-router'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { useTransaction, useTransactionAccounts } from '@/components/transactions/api'
import { useUpdateSubscription } from '@/components/subscriptions/api'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { toastIcons } from '@/components/ui/toast-icons'
import { toast } from 'sonner'
import { MoneyParts } from '@/components/common/MoneyParts'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { VestryCard } from '@/components/ui/VestryCard'
import { OVERVIEW_OUTER_CARD_SHADOW_CLASS } from '@/components/ui/overviewCardSurface'
import { cn } from '@/lib/utils'
import { dateFromLocalDateKey, getLocalDateKey } from '@/hooks/useLocalDateKey'
import type { Notification, SubscriptionResponse } from '@/shared/api/generated/model'
import { Calendar03Icon, CreditCardChangeIcon, CreditCardIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

export function SubscriptionNotificationDetails({
  item,
  subscription,
}: { item: Notification; subscription?: SubscriptionResponse }) {
  const navigate = useNavigate()
  const timezone = useProfileTimezone()
  const update = useUpdateSubscription()
  const transactionId = new URLSearchParams(item.href.split('?')[1]).get('transaction_id')
  const transaction = useTransaction(transactionId)
  const accounts = useTransactionAccounts()
  const account = accounts.data?.source_accounts.find(
    (candidate) => candidate.id === transaction.data?.source_account_id
  )
  const paused =
    subscription?.active === false || (update.isSuccess && update.data?.active === false)
  const pause = async () => {
    if (!subscription || paused || update.isPending) return
    try {
      const pausedOn = getLocalDateKey(new Date(), timezone)
      const result = await update.mutateAsync({
        id: subscription.id,
        expected_version: subscription.version,
        as_of: pausedOn,
        active: false,
      })
      let undoing = false
      const toastId = toast.success('Subscription paused', {
        icon: toastIcons.pause,
        duration: 5_000,
        action: (
          <Button
            size="xs"
            onClick={() => {
              toast.dismiss(toastId)
              navigate(`/subscriptions?subscription_id=${encodeURIComponent(subscription.id)}`)
            }}
          >
            View
          </Button>
        ),
        cancel: (
          <Button
            size="xs"
            variant="outline"
            className="ml-auto"
            onClick={async (event) => {
              if (undoing) return
              undoing = true
              const button = event.currentTarget
              button.disabled = true
              button.setAttribute('aria-busy', 'true')
              try {
                await update.mutateAsync({
                  id: subscription.id,
                  expected_version: result.version,
                  as_of: pausedOn,
                  active: true,
                })
                toast.dismiss(toastId)
                toast.success('Subscription pause undone', { icon: toastIcons.undo })
              } catch (error) {
                undoing = false
                button.disabled = false
                button.removeAttribute('aria-busy')
                toast.error(error instanceof Error ? error.message : 'Could not undo pause')
              }
            }}
          >
            Undo
          </Button>
        ),
      })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not pause subscription')
    }
  }
  const fallback = (
    <span className="flex size-14 items-center justify-center rounded-2xl bg-muted text-muted-foreground">
      <HugeiconsIcon icon={Calendar03Icon} size={26} strokeWidth={1.6} aria-hidden />
    </span>
  )
  return (
    <>
      {((transaction.isPending && Boolean(transactionId)) || accounts.isPending) && (
        <span hidden data-notification-detail-loading />
      )}
      {transaction.isError && (
        <p role="alert" className="mb-4 flex items-center gap-2 text-[13px] text-muted-foreground">
          Could not load transaction details.
          <Button
            type="button"
            size="xs"
            variant="ghost"
            disabled={transaction.isFetching}
            onClick={() => void transaction.refetch()}
          >
            Retry transaction
          </Button>
        </p>
      )}
      <VestryCard className={cn('overflow-hidden p-6 sm:p-8', OVERVIEW_OUTER_CARD_SHADOW_CLASS)}>
        {subscription ? (
          <SubscriptionBrandMark
            name={subscription.name}
            sourceUrl={subscription.source_url}
            iconSource={subscription.icon_source}
            iconUrl={subscription.icon_url}
            size="lg"
            className="size-14"
            fallback={fallback}
          />
        ) : (
          fallback
        )}
        <h1 className="mt-5 text-xl font-medium tracking-tight text-black dark:text-white">
          {item.title}
        </h1>
        <div className="mt-6 space-y-3 border-t border-border-soft pt-5 text-[13px] text-muted-foreground">
          {item.payment_amount != null && item.payment_currency && (
            <div className="flex items-center gap-3">
              <HugeiconsIcon icon={CreditCardChangeIcon} size={18} strokeWidth={1.6} aria-hidden />
              <MoneyParts
                amount={item.payment_amount}
                currency={item.payment_currency}
                options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                className="text-[13px]"
              />
            </div>
          )}
          {transaction.data?.source_account_id && (
            <div className="flex items-center gap-3">
              <HugeiconsIcon icon={CreditCardIcon} size={18} strokeWidth={1.6} className="shrink-0" aria-hidden />
              <AccountMentionPill
                compact
                mention={{
                  type: 'account',
                  id: transaction.data.source_account_id,
                  label_snapshot: account?.name ?? transaction.data.source_account,
                  card_network: account?.card_network,
                  card_last4: account?.card_last4,
                }}
              />
            </div>
          )}
          {item.payment_date && (
            <div className="flex items-center gap-3">
              <HugeiconsIcon icon={Calendar03Icon} size={18} strokeWidth={1.6} aria-hidden />
              <span>
                Renewed{' '}
                <time dateTime={item.payment_date}>
                  {dateFromLocalDateKey(item.payment_date).toLocaleDateString(undefined, {
                    month: 'long',
                    day: 'numeric',
                    year: 'numeric',
                  })}
                </time>
              </span>
            </div>
          )}
        </div>
      </VestryCard>
      {subscription && (
        <VestryCard className={cn('mt-4', OVERVIEW_OUTER_CARD_SHADOW_CLASS)}>
          <button
            type="button"
            className="flex w-full items-center gap-2 px-6 py-4 text-left text-[13px] text-destructive transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-border-strong disabled:pointer-events-none disabled:opacity-50 sm:px-8"
            disabled={paused || update.isPending}
            onClick={() => void pause()}
          >

            {paused ? 'Subscription paused' : 'Pause subscription'}
          </button>
        </VestryCard>
      )}
      {(subscription?.id ?? item.source_id) && (
        <SubscriptionPaymentHistory subscriptionId={(subscription?.id ?? item.source_id)!} />
      )}
    </>
  )
}
