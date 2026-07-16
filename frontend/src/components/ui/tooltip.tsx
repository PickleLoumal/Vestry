import * as React from 'react'

import { cn } from '@/lib/utils'

type TooltipContextValue = {
  contentId: string
  open: boolean
  setOpen: (open: boolean) => void
}

type TooltipSide = 'top' | 'right' | 'bottom' | 'left'
type TooltipAlign = 'start' | 'center' | 'end'

const tooltipSideClassName: Record<TooltipSide, string> = {
  top: 'bottom-full mb-2',
  right: 'left-full ml-2',
  bottom: 'top-full mt-2',
  left: 'right-full mr-2',
}

const tooltipAlignClassName: Record<TooltipSide, Record<TooltipAlign, string>> = {
  top: {
    start: 'left-0',
    center: 'left-1/2 -translate-x-1/2',
    end: 'right-0',
  },
  right: {
    start: 'top-0',
    center: 'top-1/2 -translate-y-1/2',
    end: 'bottom-0',
  },
  bottom: {
    start: 'left-0',
    center: 'left-1/2 -translate-x-1/2',
    end: 'right-0',
  },
  left: {
    start: 'top-0',
    center: 'top-1/2 -translate-y-1/2',
    end: 'bottom-0',
  },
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

function Tooltip({ children, className }: { children: React.ReactNode; className?: string }) {
  const [open, setOpen] = React.useState(false)
  const contentId = React.useId()

  return (
    <TooltipContext.Provider value={{ contentId, open, setOpen }}>
      <span className={cn('relative inline-flex', className)}>{children}</span>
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
  align = 'center',
  children,
}: {
  className?: string
  side?: TooltipSide
  align?: TooltipAlign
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
        tooltipSideClassName[side],
        tooltipAlignClassName[side][align],
        className
      )}
    >
      {children}
    </span>
  )
}

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger }
