import { cn } from '../../lib/utils'
import type { ButtonHTMLAttributes, ReactNode } from 'react'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  children: ReactNode
  variant?: 'primary' | 'outline'
  loading?: boolean
}

export function Button({ 
  children, 
  className, 
  variant = 'primary',
  loading = false,
  disabled,
  ...props 
}: ButtonProps) {
  const baseStyles = 'w-full py-4 font-mono text-xs uppercase tracking-widest transition-all duration-200 rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brown-900 focus-visible:ring-offset-2'
  
  const variants = {
    primary: 'vestry-btn shadow-xl shadow-brown-900/10',
    outline: 'border border-brown-900/20 text-brown-900 hover:bg-brown-900/5'
  }

  return (
    <button
      className={cn(
        baseStyles,
        variants[variant],
        (disabled || loading) && 'opacity-50 cursor-not-allowed',
        className
      )}
      disabled={disabled || loading}
      {...props}
    >
      {loading ? 'Processing...' : children}
    </button>
  )
}

