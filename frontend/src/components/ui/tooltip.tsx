import * as React from 'react'
import { createPortal } from 'react-dom'

import { cn } from '@/lib/utils'

type TooltipContextValue = {
  contentId: string
  open: boolean
  setOpen: (open: boolean) => void
  triggerRef: React.RefObject<HTMLElement | null>
}

type TooltipSide = 'top' | 'right' | 'bottom' | 'left'
type TooltipAlign = 'start' | 'center' | 'end'

const TooltipContext = React.createContext<TooltipContextValue | null>(null)

function mergeRefs<T>(...refs: Array<React.Ref<T> | undefined>) {
  return (value: T) => {
    for (const ref of refs) {
      if (typeof ref === 'function') ref(value)
      else if (ref) (ref as React.MutableRefObject<T>).current = value
    }
  }
}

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
  const triggerRef = React.useRef<HTMLElement | null>(null)

  return (
    <TooltipContext.Provider value={{ contentId, open, setOpen, triggerRef }}>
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
    ref?: React.Ref<HTMLElement>
    onBlur?: (event: React.FocusEvent<HTMLElement>) => void
    onFocus?: (event: React.FocusEvent<HTMLElement>) => void
    onMouseEnter?: (event: React.MouseEvent<HTMLElement>) => void
    onMouseLeave?: (event: React.MouseEvent<HTMLElement>) => void
  }

  const triggerProps = {
    ref: mergeRefs(context.triggerRef, childProps.ref),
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

function computeTooltipPosition(
  rect: DOMRect,
  tooltip: DOMRect,
  side: TooltipSide,
  align: TooltipAlign,
  gap: number
): { top: number; left: number } {
  let top = 0
  let left = 0

  if (side === 'top' || side === 'bottom') {
    top = side === 'top' ? rect.top - tooltip.height - gap : rect.bottom + gap
    if (align === 'start') left = rect.left
    else if (align === 'end') left = rect.right - tooltip.width
    else left = rect.left + rect.width / 2 - tooltip.width / 2
  } else {
    left = side === 'left' ? rect.left - tooltip.width - gap : rect.right + gap
    if (align === 'start') top = rect.top
    else if (align === 'end') top = rect.bottom - tooltip.height
    else top = rect.top + rect.height / 2 - tooltip.height / 2
  }

  const pad = 8
  const maxLeft = window.innerWidth - tooltip.width - pad
  const maxTop = window.innerHeight - tooltip.height - pad
  return {
    left: Math.min(Math.max(left, pad), Math.max(pad, maxLeft)),
    top: Math.min(Math.max(top, pad), Math.max(pad, maxTop)),
  }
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
  const contentRef = React.useRef<HTMLSpanElement | null>(null)
  const [coords, setCoords] = React.useState<{ top: number; left: number } | null>(null)

  React.useLayoutEffect(() => {
    if (!context?.open) {
      setCoords(null)
      return
    }

    const update = () => {
      const trigger = context.triggerRef.current
      const tooltip = contentRef.current
      if (!trigger || !tooltip) return
      setCoords(
        computeTooltipPosition(
          trigger.getBoundingClientRect(),
          tooltip.getBoundingClientRect(),
          side,
          align,
          8
        )
      )
    }

    update()
    // Second pass after first paint so measured tooltip size is accurate.
    const frame = window.requestAnimationFrame(update)
    window.addEventListener('scroll', update, true)
    window.addEventListener('resize', update)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', update, true)
      window.removeEventListener('resize', update)
    }
  }, [align, context, context?.open, side])

  if (!context?.open) {
    return null
  }

  return createPortal(
    <span
      ref={contentRef}
      id={context.contentId}
      role="tooltip"
      style={
        coords
          ? { position: 'fixed', top: coords.top, left: coords.left }
          : { position: 'fixed', top: 0, left: 0, visibility: 'hidden' }
      }
      className={cn(
        'pointer-events-none z-[100] w-max max-w-[min(24rem,calc(100vw-1rem))] whitespace-nowrap rounded-md border border-border bg-popover px-3 py-2 text-[13px] leading-snug text-popover-foreground shadow-md',
        className
      )}
    >
      {children}
    </span>,
    document.body
  )
}

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger }
