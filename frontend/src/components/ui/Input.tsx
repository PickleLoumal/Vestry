import { cn } from '../../lib/utils'
import type { InputHTMLAttributes } from 'react'

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string
}

export function Input({ label, className, id, ...props }: InputProps) {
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
      <input
        id={id}
        className={cn(
          'vestry-input w-full p-3 text-sm rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brown-900 focus-visible:ring-offset-1',
          className
        )}
        autoComplete="off"
        {...props}
      />
    </div>
  )
}

