import { useQuery } from '@tanstack/react-query'
import { customFetch } from '@/shared/api'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { CurrencyAmountInput } from '@/components/common/CurrencyAmountInput'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  AccountPicker,
  DatePickerChip,
} from '@/components/transactions/AccountTransactionCreateForm'
import type { AccountOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { currencyMoneyOptions, formatCurrencyAmountForWire } from '@/shared/currencyMoney'
import {
  Calendar03Icon,
  Cancel01Icon,
  MinusPlus02Icon,
  MinusSignIcon,
  PlusSignIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode, RefObject } from 'react'

type BalanceReconciliationDialogProps = {
  open: boolean
  account: AccountOption
  title: string
  description: string
  currentBalance: number
  targetBalanceValue: string
  currency: string
  inputStep: string
  date: string
  note: string
  inputRef: RefObject<HTMLInputElement | null>
  busy?: boolean
  error?: string | null
  onOpenChange: (open: boolean) => void
  onTargetBalanceChange: (value: string) => void
  onDateChange: (value: string) => void
  onNoteChange: (value: string) => void
  onSubmit: (expectedBalance: string) => void | Promise<void>
}

export type BalanceReconciliationPanelProps = {
  id?: string
  account: AccountOption
  targetBalanceValue: string
  currentBalanceInputValue: string
  currency: string
  inputStep: string
  date: string
  note: string
  adjustment: { direction: 'increase' | 'decrease'; amount: number | string } | null
  inputRef?: RefObject<HTMLInputElement | null>
  busy?: boolean
  error?: string | null
  readOnly?: boolean
  headerEnd?: ReactNode
  footerAction?: ReactNode
  onTargetBalanceChange: (value: string) => void
  onDateChange: (value: string) => void
  onNoteChange: (value: string) => void
}

function ReadOnlyLedgerDateChip({ value }: { value: string }) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  const label = match
    ? new Intl.DateTimeFormat('en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        timeZone: 'UTC',
      }).format(new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]))))
    : value

  return (
    <span
      aria-label={`Date: ${label}`}
      className="relative inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-control px-2.5 text-[12px] text-muted-foreground shadow-chip"
    >
      <HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} aria-hidden />
      <span className="font-medium text-strong">{label}</span>
    </span>
  )
}

export function BalanceReconciliationPanel({
  id = 'reconcile-target-balance',
  account,
  targetBalanceValue,
  currentBalanceInputValue,
  currency,
  inputStep,
  date,
  note,
  adjustment,
  inputRef,
  busy = false,
  error,
  readOnly = false,
  headerEnd,
  footerAction,
  onTargetBalanceChange,
  onDateChange,
  onNoteChange,
}: BalanceReconciliationPanelProps) {
  const moneyOptions = currencyMoneyOptions(currency)
  const adjustmentAmountLabel =
    typeof adjustment?.amount === 'number'
      ? formatCurrencyAmountForWire(adjustment.amount, currency)
      : adjustment?.amount

  return (
    <>
      <header className="flex h-14 shrink-0 items-center justify-between px-5">
        <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
          <Button asChild tone="light" className="h-[26px] gap-1.5 px-2.5 text-[13px] font-normal">
            <span>
              <HugeiconsIcon
                icon={MinusPlus02Icon}
                size={14}
                className="size-3.5"
                strokeWidth={1.7}
                aria-hidden
              />
              Reconcile
            </span>
          </Button>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={12}
            strokeWidth={1.8}
            className="shrink-0 text-disabled"
            aria-hidden
          />
          <span className="min-w-0 text-foreground">
            <AccountMentionPill
              labelClassName="font-normal"
              mention={{
                type: 'account',
                id: account.id,
                label_snapshot: account.name,
                card_network: account.card_network,
                card_last4: account.card_last4,
              }}
            />
          </span>
        </div>
        {headerEnd}
      </header>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-4">
        {readOnly ? (
          <div className="flex h-14 shrink-0 items-center rounded-full border border-border-soft bg-background py-0 pr-4 pl-2 shadow-[0_12px_32px_-28px_rgba(24,24,27,calc(0.45*var(--shadow-strength)))]">
            <MoneyParts
              amount={targetBalanceValue}
              currency={currency}
              options={moneyOptions}
              className={cn(
                'vestry-type-money ml-4 flex-1 text-right text-foreground',
                targetBalanceValue === currentBalanceInputValue && 'text-subtle'
              )}
            />
          </div>
        ) : (
          <CurrencyAmountInput
            id={id}
            currency={currency}
            amount={targetBalanceValue}
            amountInputRef={inputRef}
            amountAriaLabel="New balance"
            amountAriaInvalid={Boolean(error)}
            amountInputStep={inputStep}
            onAmountChange={onTargetBalanceChange}
            disabled={busy}
            required
            className="shrink-0"
          />
        )}

        <textarea
          aria-label="Description"
          value={note}
          onChange={(event) => onNoteChange(event.target.value)}
          placeholder="What is this reconcile for?"
          maxLength={500}
          readOnly={readOnly}
          disabled={busy}
          className="mt-3 min-h-20 w-full resize-none rounded-[16px] border-0 bg-gradient-to-b from-surface-soft/80 to-background px-3.5 py-3 text-[15px] font-normal leading-[1.5] tracking-[-0.01em] text-foreground outline-none transition-[opacity] [font-family:var(--font-family-sans)] placeholder:text-subtle focus:from-surface-soft/90 focus:to-background disabled:opacity-50"
        />

        {error ? (
          <p role="alert" className="mt-3 text-[12px] text-red-ink">
            {error}
          </p>
        ) : null}

        <footer className="mt-4 flex min-h-[30px] flex-wrap items-center gap-2 pt-1">
          <CurrencyPicker
            id={`${id}-currency`}
            value={currency}
            currencyCodes={[currency]}
            userCurrencyCodes={[currency]}
            variant="pill"
            onValueChange={() => undefined}
            disabled={busy}
            readOnly
          />
          <AccountPicker
            label="Account"
            value={account.id}
            accounts={[account]}
            onValueChange={() => undefined}
            readOnly
          />
          {readOnly ? (
            <ReadOnlyLedgerDateChip value={date} />
          ) : (
            <DatePickerChip value={date} onValueChange={onDateChange} disabled={busy} />
          )}
          {adjustment ? (
            <span
              aria-label={`${adjustment.direction === 'increase' ? 'Increase' : 'Decrease'} adjustment of ${adjustmentAmountLabel} ${currency.toUpperCase()}`}
              className="inline-flex h-7 items-center gap-1.5 rounded-full bg-control px-2.5 text-[12px] shadow-chip"
            >
              <HugeiconsIcon
                icon={adjustment.direction === 'increase' ? PlusSignIcon : MinusSignIcon}
                size={13}
                strokeWidth={1.8}
                className={
                  adjustment.direction === 'increase' ? 'text-emerald-ink' : 'text-rose-ink'
                }
                aria-hidden
              />
              <MoneyParts
                amount={adjustment.amount}
                currency={currency}
                options={moneyOptions}
                className="font-medium text-foreground"
              />
            </span>
          ) : null}
          {footerAction}
        </footer>
      </div>
    </>
  )
}

export function BalanceReconciliationDialog({
  open,
  account,
  title,
  description,
  currentBalance,
  targetBalanceValue,
  currency,
  inputStep,
  date,
  note,
  inputRef,
  busy = false,
  error,
  onOpenChange,
  onTargetBalanceChange,
  onDateChange,
  onNoteChange,
  onSubmit,
}: BalanceReconciliationDialogProps) {
  const {
    data: adjustment,
    isFetching: previewBusy,
    error: previewError,
  } = useQuery({
    queryKey: ['accounts', account.id, 'reconciliation-preview', targetBalanceValue, date],
    enabled: open && targetBalanceValue.trim() !== '',
    retry: false,
    queryFn: ({ signal }) =>
      customFetch<{ amount: string; direction: 'increase' | 'decrease'; current_balance: string }>(
        `/accounts/${account.id}/reconciliations/preview`,
        {
          method: 'POST',
          signal,
          body: { target_balance: targetBalanceValue, as_of: date },
        }
      ),
  })
  const currentBalanceInputValue = adjustment?.current_balance ?? formatCurrencyAmountForWire(currentBalance, currency)

  return (
    <Dialog open={open} onOpenChange={(next) => !busy && onOpenChange(next)}>
      <DialogContent
        className="flex max-h-[calc(100vh-2rem)] w-[calc(100vw-2rem)] max-w-[40rem] flex-col gap-0 rounded-[22px] p-0 tracking-[-0.01em] [font-family:var(--font-family-sans)]"
        overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
      >
        <DialogTitle className="sr-only">{title}</DialogTitle>
        <DialogDescription className="sr-only">{description}</DialogDescription>
        <BalanceReconciliationPanel
          account={account}
          targetBalanceValue={targetBalanceValue}
          currentBalanceInputValue={currentBalanceInputValue}
          currency={currency}
          inputStep={inputStep}
          date={date}
          note={note}
          adjustment={adjustment ?? null}
          inputRef={inputRef}
          busy={busy}
          error={error ?? (previewError instanceof Error ? previewError.message : null)}
          headerEnd={
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              aria-label="Close balance adjustment"
              disabled={busy}
              className="flex size-8 shrink-0 items-center justify-center rounded-full text-subtle transition-[color,background-color,transform] duration-150 hover:bg-muted hover:text-strong active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle/35 disabled:opacity-40"
            >
              <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
            </button>
          }
          footerAction={
            <Button
              type="button"
              size="sm"
              className="ml-auto h-7 shrink-0 px-[13px] text-[12px]"
              disabled={busy || previewBusy || !adjustment || !!previewError}
              onClick={() => adjustment && void onSubmit(adjustment.current_balance)}
            >
              Reconcile
            </Button>
          }
          onTargetBalanceChange={onTargetBalanceChange}
          onDateChange={onDateChange}
          onNoteChange={onNoteChange}
        />
      </DialogContent>
    </Dialog>
  )
}
