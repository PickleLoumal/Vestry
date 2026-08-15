import { cn } from '@/lib/utils'
import { formatCurrencyAmountForWire } from '@/shared/currencyMoney'
import type { ReactNode, Ref } from 'react'

import { CurrencyPicker } from './CurrencyPicker'

export interface CurrencyAmountInputProps {
  id: string
  currency: string
  currencyOptions: string[]
  userCurrencyCodes?: string[]
  amount: string
  onCurrencyChange: (currency: string) => void
  onAmountChange: (amount: string) => void
  onAmountBlur?: () => void
  amountInputRef?: Ref<HTMLInputElement>
  amountAriaLabel?: string
  amountAriaInvalid?: boolean
  amountPlaceholder?: string
  amountInputStep?: string
  amountLeadingContent?: ReactNode
  amountInputClassName?: string
  currencyLabelClassName?: string
  amountReadOnly?: boolean
  disabled?: boolean
  currencyDisabled?: boolean
  currencyReadOnly?: boolean
  /** Hide the currency control; keep the ISO suffix beside the amount. */
  hideCurrencyPicker?: boolean
  currencyPickerPosition?: 'start' | 'end'
  required?: boolean
  className?: string
}

/**
 * Shared money-entry control based on the reporting-currency picker.
 * Currency identity stays anchored on the left while the editable amount
 * and its ISO suffix share one visual field.
 */
export function CurrencyAmountInput({
  id,
  currency,
  currencyOptions,
  userCurrencyCodes,
  amount,
  onCurrencyChange,
  onAmountChange,
  onAmountBlur,
  amountInputRef,
  amountAriaLabel = 'Amount',
  amountAriaInvalid,
  amountPlaceholder,
  amountInputStep,
  amountLeadingContent,
  amountInputClassName,
  currencyLabelClassName,
  amountReadOnly = false,
  disabled = false,
  currencyDisabled = false,
  currencyReadOnly = false,
  hideCurrencyPicker = false,
  currencyPickerPosition = 'start',
  required = false,
  className,
}: CurrencyAmountInputProps) {
  const normalizedCurrency = currency.trim().toUpperCase()
  const accessibleAmountLabel = hideCurrencyPicker
    ? `${amountAriaLabel} (${normalizedCurrency})`
    : amountAriaLabel
  const currencyPicker = hideCurrencyPicker ? null : (
    <CurrencyPicker
      id={`${id}-currency`}
      value={normalizedCurrency}
      currencyCodes={currencyOptions}
      userCurrencyCodes={userCurrencyCodes}
      variant="embedded"
      onValueChange={onCurrencyChange}
      disabled={disabled || currencyDisabled}
      readOnly={currencyReadOnly}
    />
  )

  return (
    <div
      data-currency-amount-input
      className={cn(
        'flex h-16 min-w-0 items-center rounded-[18px] border border-zinc-100 bg-white px-3 shadow-[0_18px_45px_-34px_rgba(24,24,27,0.45)] transition-colors',
        'focus-within:border-zinc-200 focus-within:ring-2 focus-within:ring-zinc-950/[0.04]',
        disabled && 'opacity-50',
        className
      )}
    >
      {currencyPickerPosition === 'start' ? currencyPicker : null}

      <div
        className={cn(
          'flex min-w-0 flex-1 items-baseline gap-1',
          currencyPicker && currencyPickerPosition === 'start'
            ? 'ml-3 justify-end sm:ml-4'
            : currencyPicker && currencyPickerPosition === 'end'
              ? 'mr-3 justify-start sm:mr-4'
              : 'justify-end px-1'
        )}
      >
        {amountLeadingContent ? (
          <span data-currency-amount-leading className="mr-2 shrink-0">
            {amountLeadingContent}
          </span>
        ) : null}
        <input
          ref={amountInputRef}
          id={`${id}-amount`}
          type="text"
          inputMode="decimal"
          aria-label={accessibleAmountLabel}
          aria-invalid={amountAriaInvalid}
          value={amount}
          onChange={(event) => onAmountChange(event.target.value)}
          onBlur={onAmountBlur}
          placeholder={amountPlaceholder ?? formatCurrencyAmountForWire(0, normalizedCurrency)}
          step={amountInputStep}
          required={required}
          readOnly={amountReadOnly}
          disabled={disabled}
          className={cn(
            'min-w-0 flex-1 border-0 bg-transparent p-0 text-right text-[28px] font-light leading-none tracking-[-0.06em] text-zinc-950 outline-none placeholder:text-zinc-300 sm:text-[30px]',
            amountInputClassName,
            currencyPickerPosition === 'end' && 'flex-none text-left [field-sizing:content]'
          )}
        />
        <span
          aria-hidden="true"
          className={cn(
            'shrink-0 text-[19px] font-light leading-none tracking-[-0.04em] sm:text-[21px]',
            amount ? 'text-zinc-500' : 'text-zinc-300',
            currencyLabelClassName
          )}
        >
          {normalizedCurrency}
        </span>
      </div>
      {currencyPickerPosition === 'end' ? currencyPicker : null}
    </div>
  )
}
