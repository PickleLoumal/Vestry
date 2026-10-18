import type { AccountResponse } from '@/shared/api'
import { Copy01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  AnimatePresence,
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from 'motion/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { AccountArchiveSwitch } from './AccountArchiveSwitch'
import { useAccountArchiveMutation } from './useAccountArchiveMutation'
import { AccountCardDesignControl } from './AccountCardArtPicker'
import { AccountCardPresetPicker } from './AccountCardPresetPicker'

const RESIZE = { type: 'spring', stiffness: 240, damping: 30 } as const
const EASE = [0.25, 0.46, 0.45, 0.94] as const

export function useAccountCardArchive(initialAccount: AccountResponse) {
  const [account, setAccount] = useState(initialAccount)
  // Local presentation changes in the click frame; server timestamps stay canonical.
  const [optimisticArchived, setOptimisticArchived] = useState<boolean | null>(null)
  useEffect(() => setAccount(initialAccount), [initialAccount])
  const mutation = useAccountArchiveMutation()
  // The detail/mutation response is authoritative for this account. A summary
  // list can omit it during refresh and must not undo a confirmed archive.
  const archived = Boolean(account.archived_at)
  return {
    account,
    archived: optimisticArchived ?? archived,
    pending: optimisticArchived !== null || mutation.isPending,
    error: mutation.isError
      ? mutation.error.message || 'Unable to update account. Please try again.'
      : null,
    onChange: (nextArchived: boolean) => {
      setOptimisticArchived(nextArchived)
      mutation.mutate(
        { id: account.id, archived: nextArchived },
        {
          onSuccess: (response) => setAccount(response.account),
          onSettled: () => setOptimisticArchived(null),
        }
      )
    },
  }
}

export function AccountCardReveal({
  expanded,
  children,
}: { expanded: boolean; children: ReactNode }) {
  const reduced = useReducedMotion()
  const progress = useMotionValue(0)
  const opacity = useTransform(progress, [0.72, 0.96], [0, 1])
  useEffect(() => {
    const control = animate(progress, expanded ? 1 : 0, reduced ? { duration: 0 } : RESIZE)
    return () => control.stop()
  }, [expanded, progress, reduced])
  return (
    <motion.div
      initial={false}
      animate={{ gridTemplateRows: expanded ? '1fr' : '0fr' }}
      transition={reduced ? { duration: 0 } : RESIZE}
      className="relative z-[1] grid"
    >
      <motion.div
        inert={!expanded}
        aria-hidden={!expanded}
        className="min-h-0 overflow-hidden"
        style={{ opacity }}
      >
        <motion.div
          initial={false}
          animate={{ y: expanded || reduced ? 0 : 12 }}
          transition={{
            duration: reduced ? 0 : 0.34,
            delay: expanded && !reduced ? 0.06 : 0,
            ease: EASE,
          }}
        >
          {children}
        </motion.div>
      </motion.div>
    </motion.div>
  )
}

export function AccountCardSettings({
  account,
  archived,
  pending,
  error,
  onChange,
}: ReturnType<typeof useAccountCardArchive>) {
  return (
    <div>
      <AccountCardPresetPicker accountId={account.id} />
      <div className="mb-3 flex justify-center">
        <AccountCardDesignControl accountId={account.id} />
      </div>
      <div className="account-card-drawer-controls">
        <div className="account-card-drawer-row">
          <span>Archive account</span>
          <AccountArchiveSwitch
            checked={archived}
            pending={pending}
            disabled={account.is_system === true}
            onChange={onChange}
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
      </div>
      {error ? (
        <p role="alert" className="mx-2 mt-3 vestry-type-small text-destructive">
          {error}
        </p>
      ) : null}
    </div>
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
            exit={{
              opacity: 0,
              scale: reduced ? 1 : 0.85,
              filter: reduced ? 'none' : 'blur(2px)',
            }}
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
