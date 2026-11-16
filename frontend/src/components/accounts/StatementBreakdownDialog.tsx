import { MoneyParts } from '@/components/common/MoneyParts'
import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import type { CreditCardStatementResponse } from '@/shared/api/generated/model/creditCardStatementResponse'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { RepeatOffIcon, SquareUnlock01Icon, TaskDone01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'

type StatementBreakdownDialogProps = {
  open: boolean
  statement: CreditCardStatementResponse | null
  currencyCode: string
  title: string
  dateRangeLabel: string
  carryForwardBusy?: boolean
  onToggleCarryForward: (statement: CreditCardStatementResponse, disabled: boolean) => void
  manualCloseBusy?: boolean
  manualCloseError?: string | null
  onOpenChange: (open: boolean) => void
  onCloseStatement: (statement: CreditCardStatementResponse) => void
  onReopenStatement: (statement: CreditCardStatementResponse) => void
  formatManualCloseDate: (value: string) => string
}

type LedgerTone = 'line' | 'subtotal' | 'total'

function LedgerRule({ variant = 'single' }: { variant?: 'single' | 'double' }) {
  if (variant === 'double') {
    return (
      <div className="col-span-2 my-1.5 flex flex-col gap-px" aria-hidden>
        <div className="h-px bg-surface-strong" />
        <div className="h-px bg-surface-strong" />
      </div>
    )
  }
  return <div className="col-span-2 my-1 h-px bg-surface-pressed" aria-hidden />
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
              ? 'font-medium text-foreground'
              : tone === 'subtotal'
                ? 'font-medium text-strong'
                : 'font-normal text-secondary-text'
          )}
        >
          {label}
        </dt>
        {meta ? <p className="mt-0.5 text-[11px] leading-4 text-subtle">{meta}</p> : null}
      </div>
      <dd
        className={cn(
          'justify-self-end text-right text-[13px] leading-5 tabular-nums',
          tone === 'total'
            ? 'font-medium text-foreground'
            : tone === 'subtotal'
              ? 'font-medium text-foreground'
              : 'font-normal text-strong'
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
  onToggleCarryForward,
  manualCloseBusy = false,
  manualCloseError = null,
  onOpenChange,
  onCloseStatement,
  onReopenStatement,
  formatManualCloseDate,
}: StatementBreakdownDialogProps) {
  const moneyOptions = currencyMoneyOptions(currencyCode)
  const correction = statement?.balance_correction_amount ?? 0
  const showCloseStatement = Boolean(
    statement && !statement.manually_closed && statement.manual_close_actionable
  )
  const showReopenStatement = Boolean(
    statement?.manually_closed && statement.manual_close_actionable
  )
  const showCarryControl = Boolean(statement && !statement.is_open)
  const hasActions = showCarryControl || showCloseStatement || showReopenStatement

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent
        showClose
        className="w-[min(92vw,26rem)] overflow-hidden supports-[corner-shape:squircle]:rounded-[32.4px] sm:supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle]"
        aria-describedby={undefined}
      >
        <DialogHeader className="shrink-0 space-y-1.5 px-5 pb-3 pt-5 pr-14 text-left">
          <DialogTitle className="text-[14px] font-medium leading-5 tracking-[-0.02em] text-foreground">
            {title}
          </DialogTitle>
          <DialogDescription className="text-[13px] leading-5 text-muted-foreground">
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
                        <span className="whitespace-nowrap text-red-ink tabular-nums">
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
                    {statement.cycle_cash_payments !== 0 ? (
                      <LedgerLine label="Payments during cycle" amount={
                        <MoneyParts amount={statement.cycle_cash_payments} currency={currencyCode} sign="+" options={moneyOptions} />
                      } />
                    ) : null}
                    {(statement.excluded_carry_settlement_amount ?? 0) !== 0 ? (
                      <LedgerLine label="Applied to excluded prior balance" amount={
                        <MoneyParts amount={-(statement.excluded_carry_settlement_amount ?? 0)} currency={currencyCode} options={moneyOptions} />
                      } />
                    ) : null}
                    {statement.balance_basis_adjustment !== 0 ? (
                      <LedgerLine label="Opening balance adjustment" amount={
                        <MoneyParts amount={statement.balance_basis_adjustment} currency={currencyCode} options={moneyOptions} />
                      } />
                    ) : null}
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
                  label={statement.is_open ? 'Current forecast' : 'Statement amount'}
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
                  label="Payments after closing"
                  amount={
                    <MoneyParts
                      amount={statement.cash_paid_amount}
                      currency={currencyCode}
                      options={moneyOptions}
                    />
                  }
                />
                {statement.paid_amount > statement.cash_paid_amount ? (
                  <LedgerLine
                    label="Credits & adjustments after closing"
                    amount={
                      <MoneyParts
                        amount={statement.paid_amount - statement.cash_paid_amount}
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
                {statement.ledger_difference != null && statement.ledger_difference !== 0 ? (
                  <LedgerLine label="Difference from recorded transactions" meta="Check missing transactions against your bank statement." amount={
                    <MoneyParts amount={statement.ledger_difference} currency={currencyCode} options={moneyOptions} />
                  } />
                ) : null}
                {statement.excluded_carry_amount != null && statement.excluded_carry_amount !== 0 ? (
                  <>
                    <LedgerLine label="Prior balance excluded" amount={
                      <MoneyParts amount={statement.excluded_carry_amount} currency={currencyCode} options={moneyOptions} />
                    } />
                    <LedgerLine label="Planned payment" amount={
                      <MoneyParts amount={statement.planned_payment_amount} currency={currencyCode} options={moneyOptions} />
                    } />
                  </>
                ) : null}
                {statement ? (
                  <>
                    <LedgerRule variant="double" />
                    <LedgerLine
                      label={'Balance at closing'}
                      tone="total"
                      amount={
                        <span
                          className={cn(
                            statement.closing_balance_kind === 'overpaid' && 'text-emerald-ink',
                            statement.closing_balance_kind === 'owing' && 'text-red-ink'
                          )}
                        >
                          <MoneyParts
                            amount={statement.closing_balance_display}
                            currency={currencyCode}
                            sign={statement.closing_balance_kind === 'overpaid' ? '+' : ''}
                            options={moneyOptions}
                          />
                        </span>
                      }
                    />
                  </>
                ) : null}
              </dl>

              {statement.carry_forward_disabled || statement.manually_closed || manualCloseError ? (
                <div className="mt-4 flex flex-col gap-2 border-t border-border-soft pt-3 text-[12px] leading-4">
                  {statement.carry_forward_disabled ? (
                    <p className="text-muted-foreground">
                      Following derived statements start without this balance. This statement, bank-confirmed amounts and account debt remain unchanged.
                    </p>
                  ) : null}
                  {statement.manually_closed ? (
                    <div className="flex items-baseline justify-between gap-4">
                      <span className="text-muted-foreground">Manually closed</span>
                      <span className="font-medium tabular-nums text-strong">
                        {statement.manual_close_date
                          ? formatManualCloseDate(statement.manual_close_date)
                          : 'Manual'}
                      </span>
                    </div>
                  ) : null}
                  {manualCloseError ? <p className="text-red-ink">{manualCloseError}</p> : null}
                </div>
              ) : null}
            </div>

            {hasActions ? (
              <div className="shrink-0 px-5 py-3 text-[12px] text-secondary-text">
                <div className="flex flex-col gap-2">
                  {showCarryControl ? (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="w-full"
                      disabled={carryForwardBusy || !statement.id}
                      onClick={() =>
                        onToggleCarryForward(statement, !statement.carry_forward_disabled)
                      }
                    >
                      <HugeiconsIcon
                        icon={RepeatOffIcon}
                        size={14}
                        strokeWidth={1.8}
                        data-icon="inline-start"
                        aria-hidden
                      />
                      {statement.carry_forward_disabled
                        ? 'Restore carry forward'
                        : 'Disable carry forward'}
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
                      Close statement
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
                      Reopen statement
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
