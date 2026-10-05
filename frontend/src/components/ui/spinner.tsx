import { UpdateIcon } from '@radix-ui/react-icons'
import type { ComponentProps } from 'react'

import { cn } from '@/lib/utils'

function Spinner({ className, ...props }: ComponentProps<typeof UpdateIcon>) {
  return (
    <UpdateIcon
      role="status"
      aria-label="Loading"
      className={cn('size-4 animate-spin', className)}
      {...props}
    />
  )
}

function RunningSpinner({ className, ...props }: ComponentProps<'output'>) {
  return (
    <output
      aria-label="Loading"
      className={cn(
        'inline-block size-3 animate-spin rounded-full border-[1.5px] border-zinc-300 border-t-zinc-600 motion-reduce:animate-none',
        className
      )}
      {...props}
    />
  )
}

export { RunningSpinner, Spinner }
