import { divideDecimals } from '@/lib/decimal'
import {
  AccountIdentityPicker,
  uniqueRealAssetAccounts,
} from '@/components/accounts/AccountIdentityPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  type GoalArchiveActionability,
  type GoalArchiveReturnLeg,
  type GoalFunding,
  useArchiveGoal,
  usePreviewGoalArchive,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey } from '@/components/goals/goalCommand'
import {
  multiplyGoalDecimals,
  normalizeGoalDecimal,
  normalizeGoalDecimalPrecision,
} from '@/components/goals/goalDecimal'
import { goalCurrencyFractionDigits, goalMoneyOptions } from '@/components/goals/goalFundsMoney'
import { useTransactionAccounts } from '@/components/transactions/api'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { toastIcons } from '@/components/ui/toast-icons'
import { toast } from 'sonner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useRef, useState } from 'react'

type ArchiveGoal = {
  id: string
  definition: { title: string }
  funding: GoalFunding
}

type FxDraft = { settledAmount: string; executedRate: string }

function parsePositiveAmount(value: string): string | null {
  const parsed = normalizeGoalDecimal(value.replaceAll(',', '').trim())
  return parsed !== null && !parsed.startsWith('-') && parsed !== '0' ? parsed : null
}

function parsePositiveCurrencyAmount(value: string, currency: string): string | null {
  const parsed = normalizeGoalDecimalPrecision(
    value.replaceAll(',', '').trim(),
    goalCurrencyFractionDigits(currency)
  )
  return parsed !== null && !parsed.startsWith('-') && parsed !== '0' ? parsed : null
}

function errorMessage(error: unknown): string | null {
  if (!error) return null
  return error instanceof Error ? error.message : String(error)
}

function ReplacementField({
  sourceId,
  sourceName,
  accountId,
  accounts,
  disabled,
  onChange,
}: {
  sourceId: string
  sourceName: string
  accountId: string
  accounts: AccountOption[]
  disabled: boolean
  onChange: (sourceId: string, accountId: string) => void
}) {
  const label = `Return ${sourceName} funds to`
  return (
    <div className="space-y-1.5">
      <label className="block text-[12px] text-muted-foreground" htmlFor={`goal-return-${sourceId}`}>
        {label}
      </label>
      <AccountIdentityPicker
        id={`goal-return-${sourceId}`}
        label={label}
        value={accountId}
        accounts={accounts}
        disabled={disabled}
        onValueChange={(value) => onChange(sourceId, value)}
        placeholder="Choose a replacement account"
      />
    </div>
  )
}

function ReturnLeg({
  leg,
  draft,
  disabled,
  onSettledChange,
  onRateChange,
}: {
  leg: GoalArchiveReturnLeg
  draft: FxDraft | undefined
  disabled: boolean
  onSettledChange: (leg: GoalArchiveReturnLeg, value: string) => void
  onRateChange: (leg: GoalArchiveReturnLeg, value: string) => void
}) {
  const destinationCurrency = leg.destination_currency ?? leg.source_currency
  const settledAmount = parsePositiveCurrencyAmount(draft?.settledAmount ?? '', destinationCurrency) ?? leg.estimated_settled_amount
  return (
    <div className="border-t border-border-soft py-4 first:border-t-0">
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_18px_minmax(0,1fr)] sm:items-center">
        <div className="min-w-0">
          <div className="truncate text-xs text-muted-foreground">Goal account</div>
          <MoneyParts
            amount={leg.source_amount}
            currency={leg.source_currency}
            options={goalMoneyOptions(leg.source_currency)}
            className="mt-1 text-lg font-light text-foreground"
            currencyClassName="text-[0.58em] text-subtle"
          />
        </div>
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="hidden text-disabled sm:block"
          aria-hidden
        />
        <div className="min-w-0 sm:text-right">
          <div className="truncate text-xs text-muted-foreground">
            {leg.destination_account_name ?? leg.original_account_name}
          </div>
          {settledAmount == null ? <span className="text-subtle">—</span> : (
          <MoneyParts
            amount={settledAmount}
            currency={destinationCurrency}
            options={goalMoneyOptions(destinationCurrency)}
            className="mt-1 text-lg font-light text-foreground"
            currencyClassName="text-[0.58em] text-subtle"
          />
          )}
        </div>
      </div>

      {leg.is_cross_currency ? (
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="text-[12px] text-muted-foreground">
            Destination receives
            <div className="mt-1.5 flex items-baseline gap-1 border-b border-border pb-1 focus-within:border-muted-foreground">
              <input
                aria-label={`${leg.original_account_name} return amount`}
                inputMode="decimal"
                value={draft?.settledAmount ?? ''}
                onChange={(event) => onSettledChange(leg, event.target.value)}
                disabled={disabled}
                className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[17px] tabular-nums text-foreground outline-none disabled:opacity-50"
              />
              <span className="text-[11px] font-medium text-subtle">{destinationCurrency}</span>
            </div>
          </label>
          <label className="text-[12px] text-muted-foreground">
            Executed rate
            <div className="mt-1.5 flex items-baseline gap-1 border-b border-border pb-1 focus-within:border-muted-foreground">
              <span className="text-[11px] text-subtle">1 {leg.source_currency} =</span>
              <input
                aria-label={`${leg.original_account_name} executed FX rate`}
                inputMode="decimal"
                value={draft?.executedRate ?? ''}
                onChange={(event) => onRateChange(leg, event.target.value)}
                disabled={disabled}
                className="min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[17px] tabular-nums text-foreground outline-none disabled:opacity-50"
              />
              <span className="text-[11px] font-medium text-subtle">{destinationCurrency}</span>
            </div>
          </label>
          <p className="text-xs text-subtle sm:col-span-2">
            System quote: 1 {leg.source_currency} = {leg.system_fx_rate} {destinationCurrency}
          </p>
        </div>
      ) : null}
    </div>
  )
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: this confirmation owns replacement-account and per-leg FX state for one atomic archive.
export function GoalFundingArchiveDialog({
  goal,
  onClose,
}: {
  goal: ArchiveGoal
  onClose: () => void
}) {
  const previewArchive = usePreviewGoalArchive(goal.id)
  const archiveGoal = useArchiveGoal(goal.id)
  const accountsQuery = useTransactionAccounts()
  const [replacementIds, setReplacementIds] = useState<Record<string, string>>({})
  const [fxDrafts, setFxDrafts] = useState<Record<string, FxDraft>>({})
  const [actionability, setActionability] = useState<GoalArchiveActionability | null>(null)
  const preview = actionability?.preview ?? null
  const [previewDirty, setPreviewDirty] = useState(false)
  const [validationError, setValidationError] = useState<string | null>(null)
  const commandKeyRef = useRef<string | null>(null)
  commandKeyRef.current ??= createGoalCommandIdempotencyKey('archive', goal.id)
  const missingSources = (goal.funding.source_breakdown ?? []).filter((source) => !source.account_id)
  const accounts = useMemo(
    () =>
      uniqueRealAssetAccounts(
        [accountsQuery.data?.source_accounts, accountsQuery.data?.destination_accounts],
        [goal.funding.funding_account.id]
      ),
    [accountsQuery.data, goal.funding.funding_account.id]
  )
  const busy = previewArchive.isPending || archiveGoal.isPending

  const renewArchiveCommand = () => {
    commandKeyRef.current = createGoalCommandIdempotencyKey('archive', goal.id)
  }
  const currentArchiveCommandKey = () => {
    commandKeyRef.current ??= createGoalCommandIdempotencyKey('archive', goal.id)
    return commandKeyRef.current
  }

  const changeReplacement = (sourceId: string, accountId: string) => {
    setReplacementIds((current) => ({ ...current, [sourceId]: accountId }))
    setActionability(null)
    setPreviewDirty(false)
    setValidationError(null)
    previewArchive.reset()
    archiveGoal.reset()
    renewArchiveCommand()
  }

  const requestPreview = () => {
    const unresolved = missingSources.find((source) => !replacementIds[source.source_id])
    if (unresolved) {
      setValidationError(`Choose where to return funds from ${unresolved.account_name}.`)
      return
    }
    setValidationError(null)
    previewArchive.mutate(
      { replacement_account_ids: replacementIds },
      {
        onSuccess: (quote) => {
          setActionability(quote)
          setPreviewDirty(false)
          setFxDrafts(
            Object.fromEntries(
              quote.preview.return_legs
                .filter((leg) => leg.is_cross_currency)
                .map((leg) => [
                  leg.source_id,
                  {
                    settledAmount: leg.settled_amount ?? leg.estimated_settled_amount ?? '',
                    executedRate: leg.executed_fx_rate ?? leg.system_fx_rate ?? '',
                  },
                ])
            )
          )
        },
      }
    )
  }

  const changeSettledAmount = (leg: GoalArchiveReturnLeg, value: string) => {
    const destinationCurrency = leg.destination_currency ?? leg.source_currency
    const settled = parsePositiveCurrencyAmount(value, destinationCurrency)
    setFxDrafts((current) => ({
      ...current,
      [leg.source_id]: {
        settledAmount: value,
        executedRate:
          settled == null
            ? (current[leg.source_id]?.executedRate ?? '')
            : (divideDecimals(settled, leg.source_amount, 10) ?? ''),
      },
    }))
    setValidationError(null)
    archiveGoal.reset()
    renewArchiveCommand()
    setPreviewDirty(true)
  }

  const changeRate = (leg: GoalArchiveReturnLeg, value: string) => {
    const rate = parsePositiveAmount(value)
    const destinationCurrency = leg.destination_currency ?? leg.source_currency
    setFxDrafts((current) => ({
      ...current,
      [leg.source_id]: {
        settledAmount:
          rate == null
            ? (current[leg.source_id]?.settledAmount ?? '')
            : (multiplyGoalDecimals(
                leg.source_amount,
                rate,
                goalCurrencyFractionDigits(destinationCurrency)
              ) ?? ''),
        executedRate: value,
      },
    }))
    setValidationError(null)
    archiveGoal.reset()
    renewArchiveCommand()
    setPreviewDirty(true)
  }

  const executeArchivePreview = (quote: GoalArchiveActionability) => {
    if (!quote.preview.can_archive || quote.write_payload === null) {
      setValidationError(quote.preview.blockers[0] ?? 'Resolve the archive blockers first.')
      return
    }
    archiveGoal.mutate(
      {
        idempotency_key: currentArchiveCommandKey(),
        write_payload: quote.write_payload,
      },
      {
        onSuccess: () => {
          toast.success('Goal archived', { icon: toastIcons.archive })
          onClose()
        },
        onError: (error) => {
          toast.error('Could not archive goal', { description: errorMessage(error) ?? undefined })
        },
      }
    )
  }

  const confirmArchive = () => {
    if (!preview?.can_archive || !actionability) {
      setValidationError(preview?.blockers[0] ?? 'Resolve the archive blockers first.')
      return
    }
    const invalidLeg = preview.return_legs.find((leg) => {
      const draft = fxDrafts[leg.source_id]
      const destinationCurrency = leg.destination_currency ?? leg.source_currency
      return (
        leg.is_cross_currency &&
        (parsePositiveCurrencyAmount(draft?.settledAmount ?? '', destinationCurrency) == null ||
          parsePositiveAmount(draft?.executedRate ?? '') == null)
      )
    })
    if (invalidLeg) {
      setValidationError(
        `Enter a valid return amount and FX rate for ${invalidLeg.original_account_name}.`
      )
      return
    }
    if (!previewDirty) {
      executeArchivePreview(actionability)
      return
    }
    previewArchive.mutate(
      {
        replacement_account_ids: replacementIds,
        fx_overrides: Object.fromEntries(
          preview.return_legs
            .filter((leg) => leg.is_cross_currency)
            .map((leg) => [
              leg.source_id,
              {
                settled_amount:
                  parsePositiveCurrencyAmount(
                    fxDrafts[leg.source_id]?.settledAmount ?? '',
                    leg.destination_currency ?? leg.source_currency
                  ) ?? undefined,
                executed_fx_rate:
                  parsePositiveAmount(fxDrafts[leg.source_id]?.executedRate ?? '') ?? undefined,
              },
            ])
        ),
      },
      {
        onSuccess: (confirmedPreview) => {
          setActionability(confirmedPreview)
          setPreviewDirty(false)
          executeArchivePreview(confirmedPreview)
        },
      }
    )
  }

  const error =
    validationError ?? errorMessage(previewArchive.error) ?? errorMessage(archiveGoal.error)
  const isVirtual = goal.funding.funding_mode === 'virtual'

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent
        showClose={false}
        className="flex max-h-[min(620px,calc(100vh-2rem))] w-[calc(100%-2rem)] max-w-[620px] flex-col gap-0 p-0"
        overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
        onEscapeKeyDown={(event) => busy && event.preventDefault()}
        onPointerDownOutside={(event) => busy && event.preventDefault()}
      >
        <DialogHeader className="border-b border-border-soft px-6 py-5 pr-14 text-left">
          <DialogTitle className="text-base font-medium text-foreground">
            Archive funded Goal?
          </DialogTitle>
          <DialogDescription className="mt-1 text-[13px] leading-5 text-muted-foreground">
            {isVirtual
              ? 'Review each return before the goal account closes.'
              : 'The dedicated account will be unlinked. Its balance and transactions stay unchanged.'}
          </DialogDescription>
          <button
            type="button"
            aria-label="Close archive confirmation"
            onClick={onClose}
            disabled={busy}
            className="absolute right-4 top-4 flex size-8 items-center justify-center rounded-full text-subtle transition-[color,background-color,transform] duration-150 hover:bg-muted hover:text-strong active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 disabled:opacity-40"
          >
            <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
          </button>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {isVirtual ? (
            <div className="flex items-baseline justify-between gap-4 py-4">
              <span className="text-[13px] text-muted-foreground">Funds to return</span>
              <MoneyParts
                amount={goal.funding.current_amount}
                currency={goal.funding.funding_account.currency_code}
                options={goalMoneyOptions(goal.funding.funding_account.currency_code)}
                className="text-xl font-light text-foreground"
                currencyClassName="text-[0.58em] text-subtle"
              />
            </div>
          ) : null}

          {!preview && missingSources.length > 0 ? (
            <div className="space-y-4">
              <p className="text-[13px] font-medium text-foreground">
                Replace unavailable source accounts
              </p>
              {missingSources.map((source) => (
                <ReplacementField
                  key={source.source_id}
                  sourceId={source.source_id}
                  sourceName={source.account_name}
                  accountId={replacementIds[source.source_id] ?? ''}
                  accounts={accounts}
                  disabled={busy}
                  onChange={changeReplacement}
                />
              ))}
            </div>
          ) : null}

          {!preview && missingSources.length > 0 && accountsQuery.isError ? (
            <div
              className="flex items-center justify-between gap-3 text-[13px] text-red-ink"
              role="alert"
            >
              <span>Replacement accounts could not be loaded.</span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => accountsQuery.refetch()}
              >
                Retry
              </Button>
            </div>
          ) : !preview &&
            missingSources.length > 0 &&
            !accountsQuery.isLoading &&
            accounts.length === 0 ? (
            <p className="text-[13px] leading-5 text-muted-foreground">
              Add a real asset account before archiving this Goal.
            </p>
          ) : null}

          {preview ? (
            <div>
              {preview.blockers.length > 0 ? (
                <div role="alert" className="mb-4 space-y-1 text-[13px] leading-5 text-red-ink">
                  {preview.blockers.map((blocker) => (
                    <p key={blocker}>{blocker}</p>
                  ))}
                </div>
              ) : null}
              {preview.return_legs.some((leg) => leg.requires_replacement) ? (
                <div className="mb-4 space-y-4">
                  <p className="text-[13px] font-medium text-foreground">
                    Replace unavailable source accounts
                  </p>
                  {preview.return_legs
                    .filter((leg) => leg.requires_replacement)
                    .map((leg) => (
                      <ReplacementField
                        key={leg.source_id}
                        sourceId={leg.source_id}
                        sourceName={leg.original_account_name}
                        accountId={replacementIds[leg.source_id] ?? ''}
                        accounts={accounts}
                        disabled={busy}
                        onChange={changeReplacement}
                      />
                    ))}
                </div>
              ) : null}
              {preview.return_legs.map((leg) => (
                <ReturnLeg
                  key={leg.source_id}
                  leg={leg}
                  draft={fxDrafts[leg.source_id]}
                  disabled={busy}
                  onSettledChange={changeSettledAmount}
                  onRateChange={changeRate}
                />
              ))}
              {preview.return_legs.length === 0 ? (
                <p className="text-[13px] leading-5 text-muted-foreground">
                  {isVirtual
                    ? 'No funds need to be returned. The Goal account will close.'
                    : 'No transfer is required. The existing account will only be unlinked.'}
                </p>
              ) : null}
              <button
                type="button"
                onClick={() => {
                  setActionability(null)
                  setPreviewDirty(false)
                  previewArchive.reset()
                  archiveGoal.reset()
                  setValidationError(null)
                }}
                disabled={busy}
                className="mt-4 text-[12px] font-medium text-muted-foreground transition-[color] hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:opacity-50"
              >
                Change return accounts
              </button>
            </div>
          ) : null}

          {error ? (
            <p role="alert" className="text-[13px] leading-5 text-red-ink">
              {error}
            </p>
          ) : null}
        </div>

        <DialogFooter className="shrink-0 px-6 pb-5 sm:space-x-2">
          <Button type="button" variant="ghost" onClick={onClose} disabled={busy}>
            Keep goal
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={preview ? confirmArchive : requestPreview}
            disabled={
              busy ||
              (missingSources.length > 0 &&
                (accountsQuery.isLoading || accountsQuery.isError || accounts.length === 0)) ||
              (preview != null && !preview.can_archive)
            }
          >
            {preview ? 'Confirm archive' : 'Review archive'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
