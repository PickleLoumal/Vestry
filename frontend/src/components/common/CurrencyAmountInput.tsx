import { cn } from '@/lib/utils'
import { formatCurrencyAmountForWire } from '@/shared/currencyMoney'
import { AnimatedAmountInput } from './AnimatedAmountInput'
import type { Ref } from 'react'

export interface CurrencyAmountInputProps {
  id: string
  currency: string
  amount: string
  onAmountChange: (amount: string) => void
  onAmountBlur?: () => void
  amountInputRef?: Ref<HTMLInputElement>
  amountAriaLabel?: string
  amountAriaInvalid?: boolean
  amountPlaceholder?: string
  amountInputStep?: string
  size?: 'default' | 'sm'
  amountReadOnly?: boolean
  disabled?: boolean
  amountAlign?: 'start' | 'center' | 'end'
  sign?: '+' | '−'
  required?: boolean
  className?: string
}

/**
 * Shared amount entry with an ISO suffix. Currency selection belongs to the
 * owning form footer, using CurrencyPicker with the pill variant.
 */
export function CurrencyAmountInput({
  id,
  currency,
  amount,
  onAmountChange,
  onAmountBlur,
  amountInputRef,
  amountAriaLabel = 'Amount',
  amountAriaInvalid,
  amountPlaceholder,
  amountInputStep,
  size = 'default',
  amountReadOnly = false,
  disabled = false,
  amountAlign,
  required = false,
  sign,
  className,
}: CurrencyAmountInputProps) {
  const normalizedCurrency = currency.trim().toUpperCase()

  // Compact settings rows use native text entry, not the large payment-entry animation.
  if (size === 'sm') {
    return (
      <div
        data-currency-amount-input
        className={cn(
          'flex h-8 min-w-0 items-center gap-1 rounded-[9px] border border-border bg-background px-3.5 transition-colors focus-within:ring-2 focus-within:ring-border-strong',
          disabled && 'opacity-50',
          className
        )}
      >
        {sign ? <span data-amount-sign>{sign}</span> : null}
        <input
          ref={amountInputRef}
          id={`${id}-amount`}
          type="text"
          inputMode="decimal"
          aria-label={amountAriaLabel}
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
            'min-w-0 flex-1 border-0 bg-transparent p-0 text-[13px] font-normal tracking-normal text-foreground outline-none placeholder:text-disabled',
            amountAlign === 'end'
              ? 'text-right'
              : amountAlign === 'center'
                ? 'text-center'
                : 'text-left'
          )}
        />
        <span
          aria-hidden="true"
          className={cn(
            'shrink-0 text-[13px] font-normal tracking-normal',
            amount ? 'text-muted-foreground' : 'text-disabled'
          )}
        >
          {normalizedCurrency}
        </span>
      </div>
    )
  }

  return (
    <AnimatedAmountInput
      field
      inputId={`${id}-amount`}
      raw={amount}
      currency={normalizedCurrency}
      inputRef={amountInputRef}
      ariaLabel={amountAriaLabel}
      invalid={amountAriaInvalid}
      placeholder={amountPlaceholder}
      step={amountInputStep}
      required={required}
      readOnly={amountReadOnly}
      disabled={disabled}
      onChange={onAmountChange}
      onClear={() => onAmountChange('')}
      onBlur={onAmountBlur}
      align={amountAlign ?? 'center'}
      sign={sign}
      className={cn('w-full min-w-0', disabled && 'opacity-50', className)}
      style={{
        marginTop: 16,
        marginBottom: 16,
        height: 56,
      }}
    />
  )
}
