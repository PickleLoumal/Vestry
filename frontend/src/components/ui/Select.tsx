import { cn } from '../../lib/utils'
import type { SelectHTMLAttributes } from 'react'

export interface SelectOption {
  id: string
  name: string
  disabled?: boolean
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'onChange'> {
  label?: string
  options: SelectOption[]
  value: string
  onChange: (value: string) => void
  placeholder?: string
}

export function Select({ 
  label, 
  options, 
  value, 
  onChange, 
  placeholder = 'Select...', 
  className, 
  id,
  disabled,
  ...props 
}: SelectProps) {
  return (
    <div>
      {label && (
        <label 
          htmlFor={id}
          className="block text-[10px] uppercase tracking-widest text-brown-900/40 mb-2"
        >
          {label}
        </label>
      )}
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        className={cn(
          'vestry-input w-full p-3 text-sm rounded-sm appearance-none bg-white',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brown-900 focus-visible:ring-offset-1',
          'cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed',
          // Custom dropdown arrow
          'bg-[url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' fill=\'none\' viewBox=\'0 0 24 24\' stroke=\'%23292524\'%3E%3Cpath stroke-linecap=\'round\' stroke-linejoin=\'round\' stroke-width=\'2\' d=\'M19 9l-7 7-7-7\'/%3E%3C/svg%3E")]',
          'bg-[length:1.25rem] bg-[right_0.75rem_center] bg-no-repeat pr-10',
          className
        )}
        {...props}
      >
        <option value="" disabled>
          {placeholder}
        </option>
        {options.map((option) => (
          <option key={option.id} value={option.id} disabled={option.disabled}>
            {option.name}
          </option>
        ))}
      </select>
    </div>
  )
}
