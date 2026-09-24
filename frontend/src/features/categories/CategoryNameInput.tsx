import { cn } from '@/lib/utils'
import { type ComponentPropsWithoutRef, forwardRef } from 'react'

export const CategoryNameInput = forwardRef<HTMLInputElement, ComponentPropsWithoutRef<'input'>>(
  ({ className, ...props }, ref) => (
    <input
      {...props}
      ref={ref}
      className={cn(
        '-ml-1.5 box-border h-6 min-w-0 flex-1 rounded-md bg-transparent px-1.5 text-[13px] leading-5 font-medium text-zinc-900 outline-none transition-[background-color,box-shadow] duration-150 ease-out hover:bg-white hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.06)] focus:bg-white focus:shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_0_0_3px_rgba(0,0,0,0.05)]',
        className
      )}
    />
  )
)
CategoryNameInput.displayName = 'CategoryNameInput'
