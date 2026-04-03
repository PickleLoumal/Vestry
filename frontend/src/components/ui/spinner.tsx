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

export { Spinner }
