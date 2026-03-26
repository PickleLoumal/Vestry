import { cn } from '../../lib/utils'
import type { InputHTMLAttributes } from 'react'

export interface DatePickerProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'type' | 'onChange'> {
  label?: string
  value: string  // ISO date string YYYY-MM-DD
  onChange: (value: string) => void
}

export function DatePicker({ 
  label, 
  value, 
  onChange, 
  className, 
  id,
  ...props 
}: DatePickerProps) {
  return (
    <div>
      {label && (
        <label
          htmlFor={id}
          className="block text-[10px] font-medium tracking-normal text-brown-900/40 mb-2"
        >
          {label}
        </label>
      )}
      <input
        type="date"
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          'vestry-input w-full p-3 text-sm rounded-sm',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brown-900 focus-visible:ring-offset-1',
          'cursor-pointer',
          className
        )}
        {...props}
      />
    </div>
  )
}
