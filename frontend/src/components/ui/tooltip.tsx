import * as React from 'react'
import { createPortal } from 'react-dom'

import { cn } from '@/lib/utils'

// Composer behavior recovered from Codex 26.1007.30912 (w5/cSi/Jxi).
// Keep Vestry's approved surface and positioning; share one interaction owner.
function createTooltipGroup() {
  const dismissers = new Map<string, () => void>()
  let active: string | null = null
  let warmUntil = 0
  const onKey = (event: KeyboardEvent) => {
    if (event.key === 'Escape') dismissAll()
  }
  const dismissAll = () => {
    for (const dismiss of dismissers.values()) dismiss()
    active = null
    warmUntil = 0
  }
  return {
    register(id: string, dismiss: () => void) {
      if (dismissers.size === 0) {
        window.addEventListener('keydown', onKey, true)
        window.addEventListener('blur', dismissAll)
      }
      dismissers.set(id, dismiss)
      return () => {
        dismissers.delete(id)
        if (dismissers.size === 0) {
          warmUntil = 0
          window.removeEventListener('keydown', onKey, true)
          window.removeEventListener('blur', dismissAll)
        }
        if (active === id) {
          active = null
          warmUntil = 0
        }
      }
    },
    delay(duration: number) {
      return active !== null || Date.now() < warmUntil ? 0 : duration
    },
    activate(id: string) {
      for (const [otherId, dismiss] of dismissers) if (otherId !== id) dismiss()
      active = id
    },
    deactivate(id: string, skipDelay: number) {
      if (active !== id) return
      active = null
      warmUntil = Date.now() + skipDelay
    },
    dismissAll,
  }
}

const defaultGroup = createTooltipGroup()
const TooltipTimingContext = React.createContext({
  group: defaultGroup,
  delayDuration: 200,
  skipDelayDuration: 300,
})

type TooltipContextValue = {
  contentId: string
  interactive: boolean
  keepOpen: () => void
  open: boolean
  triggerRef: React.RefObject<HTMLElement | null>
  enter: (event: React.PointerEvent<HTMLElement>) => void
  move: (event: React.PointerEvent<HTMLElement>) => void
  leave: () => void
  focus: (event: React.FocusEvent<HTMLElement>) => void
  blur: () => void
  dismiss: () => void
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
  delayDuration,
  skipDelayDuration,
}: {
  children: React.ReactNode
  delayDuration?: number
  skipDelayDuration?: number
}) {
  const inherited = React.useContext(TooltipTimingContext)
  const value = React.useMemo(
    () => ({
      group: inherited.group,
      delayDuration: delayDuration ?? inherited.delayDuration,
      skipDelayDuration: skipDelayDuration ?? inherited.skipDelayDuration,
    }),
    [inherited, delayDuration, skipDelayDuration]
  )
  return <TooltipTimingContext.Provider value={value}>{children}</TooltipTimingContext.Provider>
}

function Tooltip({
  children,
  className,
  triggerPopupOpen = false,
  interactive = false,
}: {
  children: React.ReactNode
  className?: string
  triggerPopupOpen?: boolean
  interactive?: boolean
}) {
  const [open, setOpen] = React.useState(false)
  const contentId = React.useId()
  const triggerRef = React.useRef<HTMLElement | null>(null)
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  const suppressed = React.useRef(false)
  const popupOpen = React.useRef(triggerPopupOpen)
  popupOpen.current = triggerPopupOpen
  const { group, delayDuration, skipDelayDuration } = React.useContext(TooltipTimingContext)
  const cancel = React.useCallback(() => {
    if (timer.current !== null) clearTimeout(timer.current)
    timer.current = null
  }, [])
  const close = React.useCallback(() => {
    cancel()
    setOpen(false)
    group.deactivate(contentId, skipDelayDuration)
  }, [cancel, group, contentId, skipDelayDuration])
  const dismiss = React.useCallback(() => {
    suppressed.current = true
    close()
  }, [close])

  React.useEffect(() => {
    const unregister = group.register(contentId, close)
    return () => {
      cancel()
      unregister()
    }
  }, [cancel, contentId, close, group])
  React.useLayoutEffect(() => {
    if (triggerPopupOpen) dismiss()
  }, [triggerPopupOpen, dismiss])

  const show = () => {
    if (popupOpen.current || suppressed.current || triggerRef.current?.matches(':disabled')) return
    group.activate(contentId)
    setOpen(true)
  }
  const hover = (event: React.PointerEvent<HTMLElement>) => {
    if (
      event.pointerType === 'touch' ||
      event.buttons > 0 ||
      popupOpen.current ||
      suppressed.current ||
      open ||
      timer.current !== null
    )
      return
    const delay = group.delay(delayDuration)
    if (delay === 0) show()
    else
      timer.current = setTimeout(() => {
        timer.current = null
        show()
      }, delay)
  }
  return (
    <TooltipContext.Provider
      value={{
        contentId,
        interactive,
        keepOpen: cancel,
        open: open && !triggerPopupOpen,
        triggerRef,
        enter: (event) => {
          suppressed.current = popupOpen.current
          hover(event)
        },
        move: hover,
        leave: () => {
          suppressed.current = popupOpen.current
          cancel()
          if (interactive) timer.current = setTimeout(close, 150)
          else close()
        },
        focus: (event) => {
          if (!event.defaultPrevented && event.currentTarget.matches(':focus-visible')) {
            cancel()
            show()
          }
        },
        blur: () => {
          if (!popupOpen.current) suppressed.current = false
          close()
        },
        dismiss,
      }}
    >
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
  if (!context) return children
  const child = children.props as React.HTMLAttributes<HTMLElement> & {
    ref?: React.Ref<HTMLElement>
  }
  const triggerProps = {
    ref: mergeRefs(context.triggerRef, child.ref),
    'aria-describedby':
      [child['aria-describedby'], context.open ? context.contentId : undefined]
        .filter(Boolean)
        .join(' ') || undefined,
    onPointerEnter: (event: React.PointerEvent<HTMLElement>) => {
      child.onPointerEnter?.(event)
      context.enter(event)
    },
    onPointerMove: (event: React.PointerEvent<HTMLElement>) => {
      child.onPointerMove?.(event)
      context.move(event)
    },
    onPointerLeave: (event: React.PointerEvent<HTMLElement>) => {
      child.onPointerLeave?.(event)
      context.leave()
    },
    onPointerDown: (event: React.PointerEvent<HTMLElement>) => {
      child.onPointerDown?.(event)
      context.dismiss()
    },
    onClick: (event: React.MouseEvent<HTMLElement>) => {
      child.onClick?.(event)
      context.dismiss()
    },
    onContextMenu: (event: React.MouseEvent<HTMLElement>) => {
      child.onContextMenu?.(event)
      context.dismiss()
    },
    onFocus: (event: React.FocusEvent<HTMLElement>) => {
      child.onFocus?.(event)
      context.focus(event)
    },
    onBlur: (event: React.FocusEvent<HTMLElement>) => {
      child.onBlur?.(event)
      context.blur()
    },
  }
  if (asChild) return React.cloneElement(children, triggerProps)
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
  shortcut,
}: {
  className?: string
  side?: TooltipSide
  align?: TooltipAlign
  children: React.ReactNode
  shortcut?: string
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
      onPointerEnter={context.interactive ? context.keepOpen : undefined}
      onPointerLeave={context.interactive ? context.leave : undefined}
      onFocusCapture={context.interactive ? context.keepOpen : undefined}
      onBlurCapture={context.interactive ? (event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) context.leave()
      } : undefined}
      style={
        coords
          ? { position: 'fixed', top: coords.top, left: coords.left }
          : { position: 'fixed', top: 0, left: 0, visibility: 'hidden' }
      }
      className={cn(
        'vestry-tooltip-content',
        context.interactive && 'pointer-events-auto',
        shortcut && 'inline-flex items-center gap-2',
        className
      )}
    >
      {children}
      {shortcut && (
        <kbd className="-my-1 inline-flex h-5 min-w-6 shrink-0 items-center justify-center rounded-lg bg-foreground/10 px-2 font-sans text-[13px] leading-none">
          {shortcut}
        </kbd>
      )}
    </span>,
    document.body
  )
}

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger }
