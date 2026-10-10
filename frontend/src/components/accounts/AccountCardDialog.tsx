import { MoneyParts } from '@/components/common/MoneyParts'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog, DialogClose, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import type { AccountResponse } from '@/shared/api'
import { customFetch } from '@/shared/api/fetcher'
import type { AccountArchiveResponse } from '@/shared/api/generated/model/accountArchiveResponse'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { Cancel01Icon, Copy01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  AnimatePresence,
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { AccountArchiveSwitch } from './AccountArchiveSwitch'
import { AccountCardDesignControl } from './AccountCardArtPicker'
import { AccountCardColorPicker } from './AccountCardColorPicker'
import { AccountCardInteractive } from './AccountCardInteractive'
import { AccountRecentTransactions } from './AccountRecentTransactions'
import { CardNetworkLogo } from './CardNetworkLogo'
import { useAccountCardColor } from './accountCardColor'
import type { AccountCardOrigin } from './accountCardMotion'
import { resolveCardNetwork } from './cardNetwork'
import { PaymentActionButton } from './creditCardPaymentPrimitives'
import './account-card-dialog.css'

// Recovered from the reference library's AccountDrawerContent.jsx, not approximated
// from screenshots. The original demo's banking credentials/lock state are not data.
const RESIZE = { type: 'spring', stiffness: 240, damping: 30 } as const
const EASE = [0.25, 0.46, 0.45, 0.94] as const

export type AccountCardSelection = {
  account: AccountResponse
  width: number
  trigger: HTMLElement | null
  origin?: AccountCardOrigin
}

/** Owned above the carousel rows so archiving cannot unmount the open dialog. */
export function AccountCardDialog({
  selection,
  onClose,
}: {
  selection: AccountCardSelection | null
  onClose: () => void
}) {
  const navigate = useNavigate()
  const account = selection?.account
  return (
    <Dialog
      open={!!account}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      {account && selection ? (
        <VestryLightDialogContent
          className="account-card-dialog"
          data-card-flight={selection.origin ? 'true' : undefined}
          style={{ width: selection.width + 50, maxWidth: 'calc(100vw - 24px)' }}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            if (selection.trigger?.isConnected) selection.trigger.focus()
          }}
        >
          <DialogTitle className="sr-only">{account.name} card details</DialogTitle>
          <DialogDescription className="sr-only">
            View saved card information and manage account archiving in Vestry.
          </DialogDescription>
          <div className="account-card-dialog-panel">
            <AccountCardDrawerContent key={account.id} account={account} origin={selection.origin} />
          </div>
          <div className="mt-3 flex shrink-0">
            <PaymentActionButton
              label="View detail"
              onClick={() => {
                onClose()
                navigate(`/accounts/${encodeURIComponent(account.id)}`)
              }}
            />
          </div>
        </VestryLightDialogContent>
      ) : null}
    </Dialog>
  )
}

function CopyLastFour({ value }: { value: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const mounted = useRef(true)
  const reduced = useReducedMotion()
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      clearTimeout(timer.current)
    }
  }, [])
  return (
    <span className="inline-flex items-center gap-2">
      <button
        type="button"
        aria-label="Copy last four digits"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value)
            if (mounted.current) setState('copied')
          } catch {
            if (mounted.current) setState('failed')
          }
          if (!mounted.current) return
          clearTimeout(timer.current)
          timer.current = setTimeout(() => setState('idle'), 1500)
        }}
        className="flex size-6 items-center justify-center rounded focus-visible:outline-2"
      >
        <AnimatePresence mode="wait" initial={false}>
          <motion.span
            key={state === 'copied' ? 'check' : 'copy'}
            className="flex items-center"
            initial={{
              opacity: 0,
              scale: reduced ? 1 : 0.85,
              filter: reduced ? 'none' : 'blur(2px)',
            }}
            animate={{ opacity: 1, scale: 1, filter: 'blur(0px)' }}
            exit={{ opacity: 0, scale: reduced ? 1 : 0.85, filter: reduced ? 'none' : 'blur(2px)' }}
            transition={{ duration: reduced ? 0 : 0.1 }}
          >
            {state === 'copied' ? (
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                {['M3.5 8.5l3 3', 'M6.5 11.5l6-6.5'].map((path, index) => (
                  <motion.path
                    key={path}
                    d={path}
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    initial={{ pathLength: reduced ? 1 : 0 }}
                    animate={{ pathLength: 1 }}
                    transition={
                      reduced
                        ? { duration: 0 }
                        : {
                            type: 'spring',
                            stiffness: 800,
                            damping: 30,
                            delay: index * 0.06,
                          }
                    }
                  />
                ))}
              </svg>
            ) : (
              <HugeiconsIcon icon={Copy01Icon} size={16} aria-hidden />
            )}
          </motion.span>
        </AnimatePresence>
      </button>
      <output className={state === 'failed' ? 'vestry-type-small' : 'sr-only'}>
        {state === 'copied' ? 'Copied' : state === 'failed' ? 'Unable to copy' : ''}
      </output>
    </span>
  )
}

function AccountCardDrawerContent({ account: initialAccount, origin }: { account: AccountResponse; origin?: AccountCardOrigin }) {
  const [account, setAccount] = useState(initialAccount)
  const today = useLocalDateKey(useProfileTimezone())
  // Both values are calendar-date keys, not instants: UTC arithmetic avoids DST drift.
  const activityDays = account.last_activity_date
    ? Math.round((Date.parse(account.last_activity_date) - Date.parse(today)) / 86_400_000)
    : null
  const relativeActivity =
    activityDays !== null && Number.isFinite(activityDays)
      ? new Intl.RelativeTimeFormat('en', { numeric: 'auto' }).format(activityDays, 'day')
      : null
  const [cardColor, selectCardColor] = useAccountCardColor(account.id)
  const queryClient = useQueryClient()
  const [archived, setArchived] = useState(!!initialAccount.archived_at)
  const archiveMutation = useMutation({
    mutationFn: (nextArchived: boolean) =>
      customFetch<AccountArchiveResponse>(
        `/accounts/${account.id}/${nextArchived ? 'archive' : 'restore'}`,
        { method: 'POST' }
      ),
    onSuccess: (response) => {
      setAccount(response.account)
      setArchived(!!response.account.archived_at)
      void queryClient.invalidateQueries({ queryKey: ['/accounts/'] })
      void invalidateLedgerDerivedQueries(queryClient)
    },
    onError: () => setArchived(!!account.archived_at),
  })
  const [expanded, setExpanded] = useState(false)
  const reduced = useReducedMotion()
  const network = resolveCardNetwork(account.card_network, account.name)
  const progress = useMotionValue(0)
  const revealOpacity = useTransform(progress, [0.72, 0.96], [0, 1])
  const resize = reduced ? { duration: 0 } : RESIZE
  useEffect(() => {
    const control = animate(progress, expanded ? 1 : 0, reduced ? { duration: 0 } : RESIZE)
    return () => control.stop()
  }, [expanded, progress, reduced])

  return (
    <div className="account-card-drawer vestry-type-normal">
      <header className="account-card-drawer-header">
        <div className="flex min-w-0 items-center gap-2">
          <CardNetworkLogo
            network={network}
            tone="mono"
            className="h-[18px] max-w-6 object-contain"
          />
          <button
            type="button"
            aria-expanded={expanded}
            aria-label={expanded ? 'Hide card details' : 'View card details'}
            onClick={() => setExpanded((value) => !value)}
            className="relative whitespace-nowrap font-semibold focus-visible:outline-2"
          >
            <span aria-hidden className="invisible">
              View card details
            </span>
            <AnimatePresence initial={false}>
              <motion.span
                key={expanded ? 'hide' : 'view'}
                className="absolute left-0 top-0"
                initial={{ opacity: 0, y: reduced ? 0 : 4, filter: reduced ? 'none' : 'blur(2px)' }}
                animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                exit={{ opacity: 0, y: reduced ? 0 : -4, filter: reduced ? 'none' : 'blur(2px)' }}
                transition={{ duration: reduced ? 0 : 0.14, ease: EASE }}
              >
                {expanded ? 'Hide card details' : 'View card details'}
              </motion.span>
            </AnimatePresence>
          </button>
          {account.card_last4 ? (
            <span className="text-foreground/40 tabular-nums">•• {account.card_last4}</span>
          ) : null}
        </div>
        <DialogClose
          aria-label="Close card details"
          className="flex size-[34px] shrink-0 items-center justify-center bg-foreground/5 focus-visible:outline-2"
          style={{ borderRadius: 9 }}
        >
          <HugeiconsIcon icon={Cancel01Icon} size={16} aria-hidden />
        </DialogClose>
      </header>
      <AccountCardInteractive
        account={account}
        entryOrigin={origin}
        artworkOnly
        expanded={expanded}
        onExpandedChange={setExpanded}
        frozen={archived}
      />
      <AccountCardColorPicker value={cardColor} onChange={selectCardColor} />
      <div className="mb-3 flex justify-center">
        <AccountCardDesignControl accountId={account.id} />
      </div>
      <motion.div
        initial={false}
        animate={{ gridTemplateRows: expanded ? '1fr' : '0fr' }}
        transition={resize}
        className="relative z-[1] grid"
      >
        <motion.div
          inert={!expanded}
          aria-hidden={!expanded}
          className="min-h-0 overflow-hidden"
          style={{ opacity: revealOpacity }}
        >
          <motion.div
            className="account-card-drawer-controls"
            initial={false}
            animate={{ y: expanded || reduced ? 0 : 12 }}
            transition={{
              duration: reduced ? 0 : 0.34,
              delay: expanded && !reduced ? 0.06 : 0,
              ease: EASE,
            }}
          >
            <div className="account-card-drawer-row">
              <span>Archive account</span>
              <AccountArchiveSwitch
                checked={archived}
                pending={archiveMutation.isPending}
                disabled={account.is_system === true}
                onChange={(nextArchived) => {
                  setArchived(nextArchived)
                  archiveMutation.mutate(nextArchived)
                }}
              />
            </div>
            {account.card_last4 ? (
              <div className="account-card-drawer-row">
                <span>Last four digits</span>
                <span className="inline-flex items-center gap-2 tabular-nums">
                  {account.card_last4}
                  <CopyLastFour value={account.card_last4} />
                </span>
              </div>
            ) : null}
          </motion.div>
          {archiveMutation.isError ? (
            <p role="alert" className="mx-2 mt-3 vestry-type-small text-destructive">
              {archiveMutation.error.message || 'Unable to update account. Please try again.'}
            </p>
          ) : null}
        </motion.div>
      </motion.div>
      <section className="account-card-information mt-7" aria-label="Account information">
        <h3 className="account-card-drawer-heading">Account information</h3>
        <div className="account-card-drawer-panel">
          <div className="account-card-drawer-row">
            <span>Balance</span>
            <MoneyParts
              amount={account.current_balance}
              currency={account.currency_code}
              options={currencyMoneyOptions(account.currency_code)}
              className="proportional-nums"
            />
          </div>
          <div className="account-card-drawer-row">
            <span>Last activity</span>
            {relativeActivity ? (
              <time
                dateTime={account.last_activity_date ?? undefined}
                title={account.last_activity_date ?? undefined}
              >
                {relativeActivity.charAt(0).toUpperCase() + relativeActivity.slice(1)}
              </time>
            ) : (
              <span>No activity</span>
            )}
          </div>
        </div>
      </section>
      <AccountRecentTransactions accountId={account.id} />
    </div>
  )
}
