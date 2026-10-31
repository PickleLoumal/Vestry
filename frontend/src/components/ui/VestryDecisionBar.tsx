import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { Cancel01Icon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import './feedback-actions.css'

export type VestryDecisionPendingAction = 'approve' | 'reject' | null
export type VestryDecisionOutcome = 'authorized' | 'declined'

export const VESTRY_DECISION_VISIBLE_MS = 1_000

export function VestryDecisionStatusIcon({
  outcome,
}: {
  outcome: 'approved' | 'rejected' | 'pending'
}) {
  const approved = outcome === 'approved'
  if (outcome === 'pending') {
    return (
      <svg className="size-3.5 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="1.5" strokeDasharray="2 2" />
      </svg>
    )
  }

  return (
    <span
      className={cn(
        'inline-flex size-3.5 shrink-0 items-center justify-center rounded-full',
        approved ? 'bg-emerald-700 text-white' : 'bg-zinc-600 text-white'
      )}
    >
      <HugeiconsIcon
        icon={approved ? Tick02Icon : Cancel01Icon}
        size={9}
        strokeWidth={3}
        aria-hidden
      />
    </span>
  )
}

export function VestryDecisionRequest({
  icon,
  iconLabel,
  message,
  secondaryText,
  pendingAction,
  onDecision,
  rejectLabel = 'Decline',
  approveLabel = 'Authorize',
  rejectDisabled = false,
  approveDisabled = false,
  ariaLabel,
}: {
  icon: IconSvgElement
  iconLabel: string
  message: string
  secondaryText?: string | null
  pendingAction: VestryDecisionPendingAction
  onDecision: (approved: boolean) => void
  rejectLabel?: string
  approveLabel?: string
  rejectDisabled?: boolean
  approveDisabled?: boolean
  ariaLabel?: string
}) {
  return (
    <div
      data-slot="vestry-decision-request"
      role={ariaLabel ? 'group' : undefined}
      aria-label={ariaLabel}
      className="vestry-feedback-actions flex w-full min-w-0 items-center gap-2 rounded-[14px] border border-transparent bg-background/60 dark:border-border dark:bg-popover px-3 py-2 shadow-[0_1px_2px_rgba(0,0,0,calc(0.024*var(--shadow-strength))),0_0_0_1px_rgb(var(--surface-edge-rgb)/0.036)] dark:shadow-[0_4px_12px_#0000001a]"
    >
      <HugeiconsIcon
        icon={icon}
        size={15}
        strokeWidth={1.7}
        className="shrink-0 text-muted-foreground"
        role="img"
        aria-label={iconLabel}
      />
      <div className="flex min-w-0 flex-1 items-baseline gap-1.5">
        <p className="shrink-0 text-[13px] leading-5 text-strong">{message}</p>
        {secondaryText ? (
          <span className="min-w-0 truncate text-[12px] leading-5 text-subtle">
            {secondaryText}
          </span>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="xs"
          disabled={pendingAction !== null || rejectDisabled}
          aria-busy={pendingAction === 'reject'}
          aria-label={ariaLabel ? `${rejectLabel}: ${ariaLabel}` : undefined}
          onClick={() => onDecision(false)}
        >
          {rejectLabel}
        </Button>
        <Button
          type="button"
          size="xs"
          disabled={pendingAction !== null || approveDisabled}
          aria-busy={pendingAction === 'approve'}
          aria-label={ariaLabel ? `${approveLabel}: ${ariaLabel}` : undefined}
          onClick={() => onDecision(true)}
        >
          {approveLabel}
        </Button>
      </div>
    </div>
  )
}

export function VestryDecisionPill({
  outcome,
  authorizedLabel = 'Authorized',
  declinedLabel = 'Declined',
  pendingLabel = 'Pending review',
  className,
}: {
  outcome: VestryDecisionOutcome | 'pending'
  authorizedLabel?: string
  declinedLabel?: string
  pendingLabel?: string
  className?: string
}) {
  const authorized = outcome === 'authorized'
  const pending = outcome === 'pending'
  const label = pending ? pendingLabel : authorized ? authorizedLabel : declinedLabel

  return (
    <output
      data-slot="vestry-decision-pill"
      aria-label={label}
      className={cn(
        'inline-flex h-8 items-center gap-1.5 rounded-full bg-background/60 dark:bg-popover pr-3 pl-2 text-[11px] leading-[13px] font-medium shadow-[0_1px_2px_rgba(0,0,0,calc(0.024*var(--shadow-strength))),0_0_0_1px_rgb(var(--surface-edge-rgb)/0.036)] dark:shadow-[0_0_0_1px_var(--border),0_4px_12px_#0000001a]',
        pending ? 'text-[#d4a017] dark:text-yellow-ink' : authorized ? 'text-emerald-ink' : 'text-secondary-text',
        className
      )}
    >
      <VestryDecisionStatusIcon outcome={pending ? 'pending' : authorized ? 'approved' : 'rejected'} />
      <span>{label}</span>
    </output>
  )
}
