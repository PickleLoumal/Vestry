import { MoneyParts } from '@/components/common/MoneyParts'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { cn } from '@/lib/utils'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import {
  ArrowReloadHorizontalIcon,
  RepeatOffIcon,
  SquareUnlock01Icon,
  TaskDone01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'

type StatementBreakdownDialogProps = {
  open: boolean
  statement: CreditCardStatementResponse | null
  currencyCode: string
  title: string
  dateRangeLabel: string
  carryForwardBusy?: boolean
  manualCloseBusy?: boolean
  manualCloseError?: string | null
  onOpenChange: (open: boolean) => void
  onDisableCarryForward: (statement: CreditCardStatementResponse) => void
  onRestoreCarryForward: (statement: CreditCardStatementResponse) => void
  onCloseStatement: (statement: CreditCardStatementResponse) => void
  onReopenStatement: (statement: CreditCardStatementResponse) => void
  formatManualCloseDate: (value: string) => string
}

type LedgerTone = 'line' | 'subtotal' | 'total'

function LedgerRule({ variant = 'single' }: { variant?: 'single' | 'double' }) {
  if (variant === 'double') {
    return (
      <div className="col-span-2 my-1.5 flex flex-col gap-px" aria-hidden>
        <div className="h-px bg-zinc-300" />
        <div className="h-px bg-zinc-300" />
      </div>
    )
  }
  return <div className="col-span-2 my-1 h-px bg-zinc-200" aria-hidden />
}

function LedgerLine({
  label,
  amount,
  tone = 'line',
  meta,
}: {
  label: string
  amount: ReactNode
  tone?: LedgerTone
  meta?: string
}) {
  return (
    <>
      <div className="min-w-0">
        <dt
          className={cn(
            'truncate text-[13px] leading-5',
            tone === 'total'
              ? 'font-medium text-zinc-950'
              : tone === 'subtotal'
                ? 'font-medium text-zinc-800'
                : 'font-normal text-zinc-600'
          )}
        >
          {label}
        </dt>
        {meta ? <p className="mt-0.5 text-[11px] leading-4 text-zinc-400">{meta}</p> : null}
      </div>
      <dd
        className={cn(
          'justify-self-end text-right text-[13px] leading-5 tabular-nums',
          tone === 'total'
            ? 'font-medium text-zinc-950'
            : tone === 'subtotal'
              ? 'font-medium text-zinc-900'
              : 'font-normal text-zinc-800'
        )}
      >
        {amount}
      </dd>
    </>
  )
}

export function StatementBreakdownDialog({
  open,
  statement,
  currencyCode,
  title,
  dateRangeLabel,
  carryForwardBusy = false,
  manualCloseBusy = false,
  manualCloseError = null,
  onOpenChange,
  onDisableCarryForward,
  onRestoreCarryForward,
  onCloseStatement,
  onReopenStatement,
  formatManualCloseDate,
}: StatementBreakdownDialogProps) {
  const moneyOptions = currencyMoneyOptions(currencyCode)
  const correction = statement?.balance_correction_amount ?? 0
  const showDisableCarry = Boolean(
    statement && !statement.carry_forward_disabled && statement.carry_forward_kind !== 'settled'
  )
  const showRestoreCarry = Boolean(statement?.carry_forward_disabled)
  const showCloseStatement = Boolean(
    statement && !statement.manually_closed && statement.manual_close_actionable
  )
  const showReopenStatement = Boolean(
    statement?.manually_closed && statement.manual_close_actionable
  )
  const hasActions =
    showDisableCarry || showRestoreCarry || showCloseStatement || showReopenStatement

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent
        showClose
        className="w-[min(92vw,26rem)] overflow-hidden supports-[corner-shape:squircle]:rounded-[32.4px] sm:supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle]"
        aria-describedby={undefined}
      >
        <DialogHeader className="shrink-0 space-y-1.5 px-5 pb-3 pt-5 pr-14 text-left">
          <DialogTitle className="text-[14px] font-medium leading-5 tracking-[-0.02em] text-zinc-950">
            {title}
          </DialogTitle>
          <DialogDescription className="text-[13px] leading-5 text-zinc-500">
            {dateRangeLabel}
          </DialogDescription>
        </DialogHeader>

        {statement ? (
          <>
            <div className="scrollbar-hide max-h-[min(60vh,28rem)] overflow-y-auto px-5 pb-4 pt-1">
              <dl className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 gap-y-1">
                {statement.confirmed_balance != null ? (
                  <LedgerLine
                    label="Recorded statement amount"
                    amount={
                      <MoneyParts
                        amount={statement.confirmed_balance}
                        currency={currencyCode}
                        options={moneyOptions}
                      />
                    }
                  />
                ) : (
                  <>
                    <LedgerLine
                      label="Previous balance"
                      amount={
                        <MoneyParts
                          amount={statement.previous_balance_display}
                          currency={currencyCode}
                          options={moneyOptions}
                        />
                      }
                    />
                    <LedgerLine
                      label="This cycle spend"
                      amount={
                        <span className="whitespace-nowrap text-red-600 tabular-nums">
                          (
                          <MoneyParts
                            amount={statement.new_charges}
                            currency={currencyCode}
                            options={moneyOptions}
                          />
                          )
                        </span>
                      }
                    />
                    {(statement.statement_credit_amount ?? 0) !== 0 ? (
                      <LedgerLine
                        label="Credits & refunds"
                        amount={
                          <MoneyParts
                            amount={statement.statement_credit_amount ?? 0}
                            currency={currencyCode}
                            sign="+"
                            options={moneyOptions}
                          />
                        }
                      />
                    ) : null}
                  </>
                )}
                {correction !== 0 ? (
                  <LedgerLine
                    label="Balance correction"
                    amount={
                      <MoneyParts
                        amount={correction}
                        currency={currencyCode}
                        sign={correction > 0 ? '+' : ''}
                        options={moneyOptions}
                      />
                    }
                  />
                ) : null}
                <LedgerRule />
                <LedgerLine
                  label={statement.is_open ? 'Forecast before payments' : 'Statement amount'}
                  tone="subtotal"
                  amount={
                    <MoneyParts
                      amount={statement.statement_balance}
                      currency={currencyCode}
                      options={moneyOptions}
                    />
                  }
                />
                <LedgerLine
                  label="Paid"
                  amount={
                    <MoneyParts
                      amount={statement.cash_paid_amount}
                      currency={currencyCode}
                      options={moneyOptions}
                    />
                  }
                />
                {statement.later_applied_amount > 0 ? (
                  <LedgerLine
                    label="Applied from later payments"
                    amount={
                      <MoneyParts
                        amount={statement.later_applied_amount}
                        currency={currencyCode}
                        options={moneyOptions}
                      />
                    }
                  />
                ) : null}
                <LedgerLine
                  label={statement.is_open ? 'Forecast' : 'Due'}
                  tone="total"
                  amount={
                    <MoneyParts
                      amount={statement.remaining_due}
                      currency={currencyCode}
                      options={moneyOptions}
                    />
                  }
                />
                {statement ? (
                  <>
                    <LedgerRule variant="double" />
                    <LedgerLine
                      label={
                        statement.carry_forward_disabled ? 'Would carry forward' : 'Carry forward'
                      }
                      tone="total"
                      amount={
                        <span
                          className={cn(
                            statement.carry_forward_kind === 'overpaid' && 'text-emerald-600',
                            statement.carry_forward_kind === 'owing' && 'text-red-600'
                          )}
                        >
                          <MoneyParts
                            amount={statement.carry_forward_balance}
                            currency={currencyCode}
                            sign={statement.carry_forward_kind === 'overpaid' ? '+' : ''}
                            options={moneyOptions}
                          />
                        </span>
                      }
                    />
                  </>
                ) : null}
              </dl>

              {showRestoreCarry || statement.manually_closed || manualCloseError ? (
                <div className="mt-4 flex flex-col gap-2 border-t border-zinc-100 pt-3 text-[12px] leading-4">
                  {showRestoreCarry ? (
                    <div className="flex flex-col gap-1">
                      <div className="flex items-baseline justify-between gap-4">
                        <span className="text-zinc-500">Carry forward</span>
                        <span className="font-medium text-zinc-800">Disabled</span>
                      </div>
                      {statement.carry_forward_note ? (
                        <p className="text-zinc-400">{statement.carry_forward_note}</p>
                      ) : null}
                    </div>
                  ) : null}
                  {statement.manually_closed ? (
                    <div className="flex items-baseline justify-between gap-4">
                      <span className="text-zinc-500">Statement closed</span>
                      <span className="font-medium tabular-nums text-zinc-800">
                        {statement.manual_close_date
                          ? formatManualCloseDate(statement.manual_close_date)
                          : 'Manual'}
                      </span>
                    </div>
                  ) : null}
                  {manualCloseError ? <p className="text-red-600">{manualCloseError}</p> : null}
                </div>
              ) : null}
            </div>

            {hasActions ? (
              <div className="shrink-0 px-5 py-3 text-[12px] text-zinc-600">
                <div className="flex flex-col gap-2">
                  {showDisableCarry ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="w-full"
                      disabled={carryForwardBusy || !statement.id}
                      onClick={() => onDisableCarryForward(statement)}
                    >
                      <HugeiconsIcon
                        icon={RepeatOffIcon}
                        size={14}
                        strokeWidth={1.8}
                        data-icon="inline-start"
                        aria-hidden
                      />
                      Disable carry forward
                    </Button>
                  ) : null}
                  {showRestoreCarry ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="w-full"
                      disabled={carryForwardBusy || !statement.id}
                      onClick={() => onRestoreCarryForward(statement)}
                    >
                      <HugeiconsIcon
                        icon={ArrowReloadHorizontalIcon}
                        size={14}
                        strokeWidth={1.8}
                        data-icon="inline-start"
                        aria-hidden
                      />
                      {carryForwardBusy ? 'Restoring...' : 'Restore carry forward'}
                    </Button>
                  ) : null}
                  {showCloseStatement ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="w-full"
                      disabled={manualCloseBusy || !statement.id}
                      onClick={() => onCloseStatement(statement)}
                    >
                      <HugeiconsIcon
                        icon={TaskDone01Icon}
                        size={14}
                        strokeWidth={1.8}
                        data-icon="inline-start"
                        aria-hidden
                      />
                      {manualCloseBusy ? 'Closing...' : 'Close statement'}
                    </Button>
                  ) : null}
                  {showReopenStatement ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="w-full"
                      disabled={manualCloseBusy || !statement.id}
                      onClick={() => onReopenStatement(statement)}
                    >
                      <HugeiconsIcon
                        icon={SquareUnlock01Icon}
                        size={14}
                        strokeWidth={1.8}
                        data-icon="inline-start"
                        aria-hidden
                      />
                      {manualCloseBusy ? 'Reopening...' : 'Reopen statement'}
                    </Button>
                  ) : null}
                </div>
              </div>
            ) : null}
          </>
        ) : null}
      </VestryLightDialogContent>
    </Dialog>
  )
}
