import { cn } from '@/lib/utils'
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
  amountAlign = 'center',
  required = false,
  sign,
  className,
}: CurrencyAmountInputProps) {
  const normalizedCurrency = currency.trim().toUpperCase()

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
      align={amountAlign}
      sign={sign}
      className={cn(
        'w-full min-w-0',
        disabled && 'opacity-50',
        size === 'sm' && '[--amount-font-size:13px] [--amount-currency-size:13px]',
        className
      )}
      style={{
        marginTop: size === 'sm' ? 0 : 16,
        marginBottom: size === 'sm' ? 0 : 16,
        height: size === 'sm' ? 32 : 56,
      }}
    />
  )
}
