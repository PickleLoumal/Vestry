import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import {
  type Goal,
  type GoalFundingBindingInput,
  type GoalFundingMode,
  useBindGoalFunding,
  usePreviewGoalFundingBinding,
  useRebindGoalFunding,
  useUnbindGoalFunding,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey } from '@/components/goals/goalCommand'
import { useAccountsForType } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useRef, useState } from 'react'

export type GoalFundingBindingAction = 'bind' | 'rebind' | 'unbind'

function errorMessage(error: unknown): string | null {
  if (!error) return null
  return error instanceof Error ? error.message : String(error)
}

export function GoalFundingBindingDialog({
  goal,
  action,
  onClose,
}: {
  goal: Goal
  action: GoalFundingBindingAction
  onClose: () => void
}) {
  const plan = goal.definition.funding_plan
  const bind = useBindGoalFunding()
  const previewBinding = usePreviewGoalFundingBinding()
  const rebind = useRebindGoalFunding(goal.id)
  const unbind = useUnbindGoalFunding(goal.id)
  const accountsQuery = useAccountsForType('transfer', { enabled: action !== 'unbind' })
  const [fundingMode, setFundingMode] = useState<GoalFundingMode>(
    action === 'rebind' && goal.funding?.funding_mode === 'virtual' ? 'existing' : 'virtual'
  )
  const [accountId, setAccountId] = useState('')
  const [includeAccountBalance, setIncludeAccountBalance] = useState(true)
  const [fundsDisposition, setFundsDisposition] = useState<'transfer' | 'return'>('transfer')
  const [validationError, setValidationError] = useState<string | null>(null)
  const commandKeyRef = useRef<string | null>(null)
  if (commandKeyRef.current === null) {
    commandKeyRef.current = createGoalCommandIdempotencyKey(action, goal.id)
  }
  const accounts = useMemo(
    () =>
      uniqueRealAssetAccounts(
        [accountsQuery.data?.source_accounts, accountsQuery.data?.destination_accounts],
        goal.funding ? [goal.funding.funding_account.id] : []
      ).filter((account) => account.currency_code === plan?.currency),
    [accountsQuery.data, goal.funding, plan?.currency]
  )
  const busy = previewBinding.isPending || bind.isPending || rebind.isPending || unbind.isPending
  const requestError =
    validationError ??
    errorMessage(previewBinding.error) ??
    errorMessage(bind.error) ??
    errorMessage(rebind.error) ??
    errorMessage(unbind.error)

  const close = () => {
    if (!busy) onClose()
  }

  const renewCommand = () => {
    commandKeyRef.current = createGoalCommandIdempotencyKey(action, goal.id)
  }
  const currentCommandKey = () => {
    commandKeyRef.current ??= createGoalCommandIdempotencyKey(action, goal.id)
    return commandKeyRef.current
  }

  const submit = async () => {
    setValidationError(null)
    if (!plan) {
      setValidationError('Add a funding plan to the Goal definition before binding an account.')
      return
    }
    try {
      const actionability = await previewBinding.mutateAsync({
        goal_id: goal.id,
        request:
          action === 'unbind'
            ? { action: 'unbind' }
            : {
                action,
                funding_mode: fundingMode,
                include_account_balance: fundingMode === 'existing' ? includeAccountBalance : false,
                ...(action === 'rebind' ? { funds_disposition: fundsDisposition } : {}),
                ...(fundingMode === 'existing' ? { existing_account_id: accountId } : {}),
              },
      })
      if (!actionability.can_execute) {
        setValidationError(
          actionability.blockers[0] ?? 'This funding binding change is not actionable.'
        )
        return
      }
      if (action === 'unbind') {
        await unbind.mutateAsync({
          idempotency_key: currentCommandKey(),
          expected_state: actionability.expected_state,
          reason: 'Removed from Goals workspace',
        })
      } else {
        if (actionability.funding_mode === null) {
          throw new Error('Funding binding preview returned no funding mode.')
        }
        if (
          actionability.funding_mode === 'existing' &&
          actionability.selected_account_id === null
        ) {
          throw new Error('Funding binding preview returned no selected account.')
        }
        if (fundingMode === 'existing' && !accountId) {
          setValidationError(`Choose an existing ${plan.currency} asset account.`)
          return
        }
        const binding: GoalFundingBindingInput =
          actionability.funding_mode === 'existing'
            ? {
                idempotency_key: currentCommandKey(),
                expected_state: actionability.expected_state,
                funding_mode: 'existing',
                existing_account_id: actionability.selected_account_id as string,
                include_account_balance: includeAccountBalance,
              }
            : {
                idempotency_key: currentCommandKey(),
                expected_state: actionability.expected_state,
                funding_mode: 'virtual',
                include_account_balance: false,
              }
        if (action === 'bind') {
          await bind.mutateAsync({ goal_id: goal.id, binding })
        } else {
          if (!actionability.current_funding_source_revision) {
            throw new Error('Funding state changed before the rebind could be prepared.')
          }
          await rebind.mutateAsync({
            ...binding,
            funds_disposition: fundsDisposition,
            expected_funding_source_revision: actionability.current_funding_source_revision,
            reason: 'Changed from Goals workspace',
          })
        }
      }
      onClose()
    } catch {
      // The owning mutation exposes the command failure without changing the selected binding.
    }
  }

  const title =
    action === 'bind'
      ? 'Bind funding account'
      : action === 'rebind'
        ? 'Change funding account'
        : 'Remove funding account?'

  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent
        aria-describedby={undefined}
        showClose={false}
        className="flex max-h-[min(520px,calc(100vh-2rem))] w-[calc(100%-2rem)] max-w-[520px] flex-col gap-0 p-0"
        overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
        onEscapeKeyDown={(event) => busy && event.preventDefault()}
        onPointerDownOutside={(event) => busy && event.preventDefault()}
      >
        <DialogHeader className="px-6 pb-3 pt-5 pr-14 text-left">
          <DialogTitle className="text-[14px] font-medium text-zinc-950">{title}</DialogTitle>
          <button
            type="button"
            aria-label={`Close ${title.toLowerCase()}`}
            onClick={close}
            disabled={busy}
            className="absolute right-4 top-4 flex size-8 items-center justify-center rounded-full text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:opacity-40"
          >
            <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
          </button>
        </DialogHeader>

        {action !== 'unbind' ? (
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 pb-4 pt-1 scrollbar-hide">
            <div className="flex gap-2" aria-label="Funding account type">
              <Button
                type="button"
                size="sm"
                variant={fundingMode === 'virtual' ? 'default' : 'outline'}
                onClick={() => {
                  setFundingMode('virtual')
                  setAccountId('')
                  setValidationError(null)
                  renewCommand()
                }}
                disabled={busy}
              >
                Virtual account
              </Button>
              <Button
                type="button"
                size="sm"
                variant={fundingMode === 'existing' ? 'default' : 'outline'}
                onClick={() => {
                  setFundingMode('existing')
                  setValidationError(null)
                  renewCommand()
                }}
                disabled={busy}
              >
                Existing account
              </Button>
            </div>

            {fundingMode === 'virtual' ? (
              <div className="rounded-xl bg-zinc-50 px-4 py-3">
                <p className="text-xs text-zinc-500">Funding currency</p>
                <p className="mt-1 text-sm font-medium text-zinc-950">
                  {plan?.currency ?? 'Unavailable'}
                </p>
              </div>
            ) : (
              <div className="space-y-2">
                <label className="block text-[12px] text-zinc-500" htmlFor="goal-funding-account">
                  Existing {plan?.currency ?? ''} account
                </label>
                <AccountIdentityPicker
                  id="goal-funding-account"
                  label="Funding account"
                  value={accountId}
                  accounts={accounts}
                  onValueChange={(value) => {
                    setAccountId(value)
                    setValidationError(null)
                    renewCommand()
                  }}
                  disabled={busy}
                  loading={accountsQuery.isLoading}
                  emptyMessage={`No ${plan?.currency ?? ''} asset accounts found.`}
                />
                <div className="flex min-h-10 items-center justify-between gap-4 border-t border-zinc-100 pt-3">
                  <label
                    className="text-[13px] text-zinc-700"
                    htmlFor="goal-include-account-balance"
                  >
                    Include account balance
                  </label>
                  <Switch
                    id="goal-include-account-balance"
                    checked={includeAccountBalance}
                    onCheckedChange={(checked) => {
                      setIncludeAccountBalance(checked)
                      setValidationError(null)
                      renewCommand()
                    }}
                    disabled={busy}
                  />
                </div>
                {accountsQuery.isError ? (
                  <div
                    className="flex items-center justify-between gap-3 text-[13px] text-red-600"
                    role="alert"
                  >
                    <span>Accounts could not be loaded.</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => accountsQuery.refetch()}
                    >
                      Retry
                    </Button>
                  </div>
                ) : !accountsQuery.isLoading && accounts.length === 0 ? (
                  <output className="text-[13px] text-zinc-500">
                    Add a {plan?.currency ?? ''} asset account or use a virtual account.
                  </output>
                ) : null}
              </div>
            )}
            {action === 'rebind' ? (
              <div className="space-y-2">
                <p className="text-[12px] text-zinc-500">Existing Goal funds</p>
                <div className="grid grid-cols-2 gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant={fundsDisposition === 'transfer' ? 'default' : 'outline'}
                    onClick={() => {
                      setFundsDisposition('transfer')
                      renewCommand()
                    }}
                    disabled={busy}
                  >
                    Move to new account
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant={fundsDisposition === 'return' ? 'default' : 'outline'}
                    onClick={() => {
                      setFundsDisposition('return')
                      renewCommand()
                    }}
                    disabled={busy}
                  >
                    Return to sources
                  </Button>
                </div>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="px-6 pb-4 pt-1 text-[13px] leading-5 text-zinc-600">
            {goal.funding?.funding_account.name ?? 'The current funding account'} will no longer
            contribute to this Goal’s funding progress.
          </div>
        )}

        {requestError ? (
          <p role="alert" className="px-6 pb-3 text-[13px] leading-5 text-red-600">
            {requestError}
          </p>
        ) : null}

        <DialogFooter className="shrink-0 px-6 py-3 sm:space-x-2">
          <Button type="button" variant="outline" size="sm" onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button
            type="button"
            variant={action === 'unbind' ? 'destructive' : 'default'}
            size="sm"
            onClick={() => void submit()}
            disabled={
              busy || !plan || (action !== 'unbind' && fundingMode === 'existing' && !accountId)
            }
          >
            {busy
              ? action === 'unbind'
                ? 'Removing…'
                : 'Saving…'
              : action === 'bind'
                ? 'Bind account'
                : action === 'rebind'
                  ? 'Change account'
                  : 'Remove binding'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
