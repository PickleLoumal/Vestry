import { VestryAccountPill } from '@/components/accounts/VestryAccountPill'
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
import {
  currencyAmountInputToWire,
  currencyMoneyOptions,
  currencyTolerance,
  formatCurrencyAmountForWire,
} from '@/shared/currencyMoney'
import {
  Calendar03Icon,
  Cancel01Icon,
  MinusPlus02Icon,
  MinusSignIcon,
  PlusSignIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode, RefObject } from 'react'

export type BalanceAdjustment = {
  direction: 'increase' | 'decrease'
  amount: number
}

export function resolveBalanceAdjustment(
  currentBalance: number,
  targetBalanceValue: string,
  currency: string
): BalanceAdjustment | null {
  const targetWire = currencyAmountInputToWire(targetBalanceValue, currency)
  if (targetWire == null) return null

  const difference = Number(targetWire) - currentBalance
  if (!Number.isFinite(difference) || Math.abs(difference) <= currencyTolerance(currency)) {
    return null
  }

  return {
    direction: difference > 0 ? 'increase' : 'decrease',
    amount: Math.abs(difference),
  }
}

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
  onSubmit: () => void | Promise<void>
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
      className="relative inline-flex h-[26px] items-center gap-1.5 rounded-full border-0 bg-white px-2.5 text-[12px] text-zinc-500 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)]"
    >
      <HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} aria-hidden />
      <span className="font-medium text-zinc-800">{label}</span>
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
        <div className="flex min-w-0 items-center gap-1.5 text-[13px] text-zinc-500">
          <span className="inline-flex h-[26px] shrink-0 items-center gap-1.5 rounded-full border-0 bg-white px-2.5 shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)]">
            <HugeiconsIcon icon={MinusPlus02Icon} size={14} strokeWidth={1.7} aria-hidden />
            Reconcile
          </span>
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={12}
            strokeWidth={1.8}
            className="shrink-0 text-zinc-300"
            aria-hidden
          />
          <VestryAccountPill
            variant="account"
            size="inline"
            accountName={account.name}
            cardLast4={account.card_last4}
            network={account.card_network}
            className="h-[26px] max-w-[18rem]"
          />
        </div>
        {headerEnd}
      </header>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-4">
        {readOnly ? (
          <div className="flex h-14 shrink-0 items-center rounded-full border border-zinc-100 bg-white py-0 pr-4 pl-2 shadow-[0_12px_32px_-28px_rgba(24,24,27,0.45)]">
            <CurrencyPicker
              id={`${id}-currency`}
              value={currency}
              currencyCodes={[currency]}
              userCurrencyCodes={[currency]}
              variant="embedded"
              onValueChange={() => undefined}
              readOnly
            />
            <MoneyParts
              amount={targetBalanceValue}
              currency={currency}
              options={moneyOptions}
              className={cn(
                'vestry-type-money ml-4 flex-1 text-right text-zinc-950',
                targetBalanceValue === currentBalanceInputValue && 'text-zinc-400'
              )}
            />
          </div>
        ) : (
          <CurrencyAmountInput
            id={id}
            currency={currency}
            currencyOptions={[currency]}
            userCurrencyCodes={[currency]}
            amount={targetBalanceValue}
            amountInputRef={inputRef}
            amountAriaLabel="New balance"
            amountAriaInvalid={Boolean(error)}
            amountInputStep={inputStep}
            amountInputClassName={cn(
              'min-w-[3ch] max-w-full flex-none text-[22px] font-light tracking-[-0.02em] [field-sizing:content] [font-family:var(--font-family-sans)] sm:text-[24px]',
              targetBalanceValue === currentBalanceInputValue && 'text-zinc-400'
            )}
            currencyLabelClassName="text-[15px] font-light tracking-[-0.01em] [font-family:var(--font-family-sans)] sm:text-[16px]"
            onCurrencyChange={() => undefined}
            onAmountChange={onTargetBalanceChange}
            currencyReadOnly
            disabled={busy}
            required
            className="h-14 shrink-0 rounded-full border-zinc-100 py-0 pr-4 pl-2 shadow-[0_12px_32px_-28px_rgba(24,24,27,0.45)]"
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
          className="mt-3 min-h-20 w-full resize-none rounded-[16px] border-0 bg-gradient-to-b from-zinc-50/80 to-white px-3.5 py-3 text-[15px] font-normal leading-[1.5] tracking-[-0.01em] text-zinc-900 outline-none transition-[opacity] [font-family:var(--font-family-sans)] placeholder:text-zinc-400 focus:from-zinc-50/90 focus:to-white disabled:opacity-50"
        />

        {error ? (
          <p role="alert" className="mt-3 text-[12px] text-red-600">
            {error}
          </p>
        ) : null}

        <footer className="mt-4 flex min-h-[30px] flex-wrap items-center gap-2 pt-1">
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
              className="inline-flex h-7 items-center gap-1.5 rounded-full bg-white px-2.5 text-[12px] shadow-[0_0_0_1px_rgba(0,0,0,0.055),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_rgba(0,0,0,0.025)]"
            >
              <HugeiconsIcon
                icon={adjustment.direction === 'increase' ? PlusSignIcon : MinusSignIcon}
                size={13}
                strokeWidth={1.8}
                className={
                  adjustment.direction === 'increase' ? 'text-emerald-600' : 'text-rose-600'
                }
                aria-hidden
              />
              <MoneyParts
                amount={adjustment.amount}
                currency={currency}
                options={moneyOptions}
                className="font-medium text-zinc-900"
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
  const adjustment = resolveBalanceAdjustment(currentBalance, targetBalanceValue, currency)
  const currentBalanceInputValue = formatCurrencyAmountForWire(currentBalance, currency)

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
          adjustment={adjustment}
          inputRef={inputRef}
          busy={busy}
          error={error}
          headerEnd={
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              aria-label="Close balance adjustment"
              disabled={busy}
              className="flex size-8 shrink-0 items-center justify-center rounded-full text-zinc-400 transition-[color,background-color,transform] duration-150 hover:bg-zinc-100 hover:text-zinc-800 active:scale-[0.96] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400/35 disabled:opacity-40"
            >
              <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
            </button>
          }
          footerAction={
            <Button
              type="button"
              size="sm"
              className="ml-auto h-7 rounded-full px-3 text-[12px]"
              disabled={busy}
              onClick={() => void onSubmit()}
            >
              {busy ? 'Reconciling…' : 'Reconcile'}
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
