import * as React from 'react'

import { cn } from '@/lib/utils'

type TooltipContextValue = {
  contentId: string
  open: boolean
  setOpen: (open: boolean) => void
}

const TooltipContext = React.createContext<TooltipContextValue | null>(null)

function TooltipProvider({
  children,
}: {
  children: React.ReactNode
  delayDuration?: number
}) {
  return <>{children}</>
}

function Tooltip({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = React.useState(false)
  const contentId = React.useId()

  return (
    <TooltipContext.Provider value={{ contentId, open, setOpen }}>
      <span className="relative inline-flex">{children}</span>
    </TooltipContext.Provider>
  )
}

function TooltipTrigger({
  asChild,
  children,
}: {
  asChild?: boolean
  children: React.ReactElement
}) {
  const context = React.useContext(TooltipContext)
  if (!context) {
    return children
  }
  const childProps = children.props as {
    onBlur?: (event: React.FocusEvent<HTMLElement>) => void
    onFocus?: (event: React.FocusEvent<HTMLElement>) => void
    onMouseEnter?: (event: React.MouseEvent<HTMLElement>) => void
    onMouseLeave?: (event: React.MouseEvent<HTMLElement>) => void
  }

  const triggerProps = {
    'aria-describedby': context.open ? context.contentId : undefined,
    onBlur: (event: React.FocusEvent<HTMLElement>) => {
      childProps.onBlur?.(event)
      context.setOpen(false)
    },
    onFocus: (event: React.FocusEvent<HTMLElement>) => {
      childProps.onFocus?.(event)
      context.setOpen(true)
    },
    onMouseEnter: (event: React.MouseEvent<HTMLElement>) => {
      childProps.onMouseEnter?.(event)
      context.setOpen(true)
    },
    onMouseLeave: (event: React.MouseEvent<HTMLElement>) => {
      childProps.onMouseLeave?.(event)
      context.setOpen(false)
    },
  }

  if (asChild) {
    return React.cloneElement(children, triggerProps)
  }

  return <span {...triggerProps}>{children}</span>
}

function TooltipContent({
  className,
  side = 'top',
  children,
}: {
  className?: string
  side?: 'top' | 'right' | 'bottom' | 'left'
  children: React.ReactNode
}) {
  const context = React.useContext(TooltipContext)
  if (!context?.open) {
    return null
  }

  return (
    <span
      id={context.contentId}
      role="tooltip"
      className={cn(
        'pointer-events-none absolute z-50 max-w-xs whitespace-nowrap rounded-md border border-border bg-popover px-3 py-2 text-[13px] leading-snug text-popover-foreground shadow-md',
        side === 'top' && 'bottom-full left-1/2 mb-2 -translate-x-1/2',
        side === 'bottom' && 'left-1/2 top-full mt-2 -translate-x-1/2',
        side === 'left' && 'right-full top-1/2 mr-2 -translate-y-1/2',
        side === 'right' && 'left-full top-1/2 ml-2 -translate-y-1/2',
        className
      )}
    >
      {children}
    </span>
  )
}

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger }
