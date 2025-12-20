import { cn } from '../../lib/utils'
import type { ReactNode } from 'react'

export interface CardProps {
  children: ReactNode
  className?: string
  hover?: boolean
}

export function Card({ children, className, hover = false }: CardProps) {
  return (
    <div className={cn(
      // Base: Light grey background, thin grey border, no rounding (or minimal)
      'bg-[#FAFAFA] border border-[#E6E6E6] p-6',
      // Hover: Minimal lift via border darkening and very subtle shadow
      hover && 'transition-all duration-300 hover:border-[#D0D0D0] hover:shadow-[0_4px_20px_-12px_rgba(0,0,0,0.08)]',
      className
    )}>
      {children}
    </div>
  )
}

export interface CardHeaderProps {
  children: ReactNode
  className?: string
}

export function CardHeader({ children, className }: CardHeaderProps) {
  return (
    <div className={cn('p-6 pb-0', className)}>
      {children}
    </div>
  )
}

export interface CardContentProps {
  children: ReactNode
  className?: string
}

export function CardContent({ children, className }: CardContentProps) {
  return (
    <div className={cn('p-6', className)}>
      {children}
    </div>
  )
}

export interface CardTitleProps {
  children: ReactNode
  className?: string
}

export function CardTitle({ children, className }: CardTitleProps) {
  return (
    <h3 className={cn('text-lg font-serif font-medium text-black tracking-tight', className)}>
      {children}
    </h3>
  )
}

export interface CardDescriptionProps {
  children: ReactNode
  className?: string
}

export function CardDescription({ children, className }: CardDescriptionProps) {
  return (
    <p className={cn('text-sm text-[#666] mt-1 font-sans', className)}>
      {children}
    </p>
  )
}

export interface CardFooterProps {
  children: ReactNode
  className?: string
}

export function CardFooter({ children, className }: CardFooterProps) {
  return (
    <div className={cn('p-6 pt-0 flex items-center mt-auto border-t border-[#E6E6E6]', className)}>
      {children}
    </div>
  )
}
