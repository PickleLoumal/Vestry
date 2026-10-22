import * as PopoverPrimitive from '@radix-ui/react-popover'
import * as React from 'react'
import { flushSync } from 'react-dom'
import { useReducedMotion } from 'framer-motion'
import { animated, useSpring } from '@react-spring/web'

import { cn } from '@/lib/utils'

export interface PopoverMotionOptions {
  onExitComplete: () => void
  onClickThrough: (element: HTMLElement) => void
}
export interface PopoverControlProps {
  open?: boolean
  defaultOpen?: boolean
  onOpenChange?: (open: boolean) => void
  motion?: PopoverMotionOptions
}

export function usePopoverOpenState({
  open,
  defaultOpen = false,
  onOpenChange,
}: PopoverControlProps) {
  const [internalOpen, setInternalOpen] = React.useState(defaultOpen)
  const setOpen = React.useCallback(
    (next: boolean) => {
      if (open === undefined) setInternalOpen(next)
      onOpenChange?.(next)
    },
    [open, onOpenChange]
  )
  return [open ?? internalOpen, setOpen] as const
}

const MotionContext = React.createContext<{
  open: boolean
  options: PopoverMotionOptions
  close: () => void
} | null>(null)

function Popover({
  motion: options,
  ...props
}: React.ComponentProps<typeof PopoverPrimitive.Root> & {
  motion?: PopoverMotionOptions
}) {
  // Each root owns its context, so nested currency pickers keep their own lifecycle.
  return (
    <MotionContext.Provider
      value={
        options
          ? {
              open: props.open === true,
              options,
              close: () => props.onOpenChange?.(false),
            }
          : null
      }
    >
      <PopoverPrimitive.Root {...props} />
    </MotionContext.Provider>
  )
}

const PopoverTrigger = PopoverPrimitive.Trigger

const PopoverAnchor = PopoverPrimitive.Anchor

const PopoverContent = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof PopoverPrimitive.Content>
>(({ className, align = 'center', sideOffset = 4, ...props }, ref) => {
  const lifecycle = React.useContext(MotionContext)
  if (lifecycle)
    return (
      <SpringPopoverContent
        {...props}
        align={align}
        sideOffset={sideOffset}
        className={className}
        ref={ref}
        lifecycle={lifecycle}
      />
    )
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Content
        ref={ref}
        align={align}
        sideOffset={sideOffset}
        className={cn(
          'z-50 w-72 rounded-md border bg-popover p-4 text-popover-foreground shadow-md outline-none data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[side=bottom]:slide-in-from-top-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 origin-[--radix-popover-content-transform-origin]',
          className
        )}
        {...props}
      />
    </PopoverPrimitive.Portal>
  )
})
PopoverContent.displayName = PopoverPrimitive.Content.displayName

const SpringPopoverContent = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof PopoverPrimitive.Content> & {
    lifecycle: NonNullable<React.ContextType<typeof MotionContext>>
  }
>(function SpringPopoverContent(
  { lifecycle, className, children, style, onCloseAutoFocus, onPointerDownOutside, ...props },
  ref
) {
  const { open, options, close } = lifecycle
  const reducedMotion = useReducedMotion()
  const body = React.useRef<HTMLDivElement>(null)
  const [measured, setMeasured] = React.useState(false)
  const [geometry, geometryApi] = useSpring(() => ({ height: 0 }))
  const current = React.useRef(lifecycle)
  current.current = lifecycle
  const started = React.useRef(false)
  const appearance = useSpring({
    from: { opacity: 0, scale: 0.98 },
    to: open ? { opacity: 2, scale: 1 } : { opacity: 0, scale: 0.98 },
    config: { tension: open ? 1500 : 2500, friction: 100, precision: open ? 0.001 : 0.01 },
    immediate: Boolean(reducedMotion),
    onStart: () => {
      started.current = true
    },
    onRest: () => {
      if (!current.current.open) current.current.options.onExitComplete()
    },
  })
  React.useLayoutEffect(() => {
    // Linear skips an invisible exit if closed before the first animation frame.
    if (!open && !started.current) options.onExitComplete()
  }, [open, options])
  React.useLayoutEffect(() => {
    const node = body.current
    if (!node || typeof ResizeObserver === 'undefined') return
    let initial = true
    const observer = new ResizeObserver(() => {
      if (!current.current.open) return
      const shell = node.parentElement
      if (!shell) return
      const css = getComputedStyle(shell)
      const next =
        node.offsetHeight +
        Number.parseFloat(css.paddingTop || '0') +
        Number.parseFloat(css.paddingBottom || '0') +
        Number.parseFloat(css.borderTopWidth || '0') +
        Number.parseFloat(css.borderBottomWidth || '0')
      void geometryApi.start({
        height: next,
        immediate: initial || Boolean(reducedMotion),
        config: { tension: 30000, friction: 500, precision: 0.2 },
      })
      initial = false
      setMeasured(true)
    })
    observer.observe(node)
    return () => {
      observer.disconnect()
      geometryApi.stop()
    }
  }, [geometryApi, reducedMotion])
  return (
    <PopoverPrimitive.Portal forceMount>
      <>
        {open ? (
          <div
            data-pill-menu-backdrop=""
            className="fixed inset-0 z-50"
            onMouseDown={(event) => {
              if (event.button === 2) return
              event.preventDefault()
              event.stopPropagation()
              const { clientX, clientY } = event
              flushSync(close)
              // The requested handoff must survive an immediate/reduced-motion exit.
              setTimeout(() => {
                const target = document.elementFromPoint(clientX, clientY)
                if (target instanceof HTMLElement) options.onClickThrough(target)
              }, 0)
            }}
            onContextMenu={(event) => {
              event.preventDefault()
              event.stopPropagation()
              const { clientX, clientY, buttons } = event
              flushSync(close)
              setTimeout(() => {
                const target = document.elementFromPoint(clientX, clientY)
                target?.dispatchEvent(
                  new MouseEvent('contextmenu', {
                    bubbles: true,
                    cancelable: true,
                    clientX,
                    clientY,
                    buttons,
                  })
                )
              }, 0)
            }}
          />
        ) : null}
        <PopoverPrimitive.Content
          {...props}
          ref={ref}
          forceMount
          asChild
          onPointerDownOutside={(event) => {
            onPointerDownOutside?.(event)
            // Radix's pointerdown must not remove the backdrop before its mousedown handoff.
            const target = event.detail.originalEvent.target
            if (target instanceof Element && target.hasAttribute('data-pill-menu-backdrop'))
              event.preventDefault()
          }}
          onCloseAutoFocus={(event) => {
            onCloseAutoFocus?.(event)
            // The coordinator restores focus after exit, or hands it to the next menu.
            event.preventDefault()
          }}
          className={cn(
            'z-50 w-72 rounded-md border bg-popover p-4 text-popover-foreground shadow-md outline-none',
            className
          )}
          style={{ ...style, pointerEvents: open ? style?.pointerEvents : 'none' }}
        >
          <animated.div
            data-pill-menu-phase={open ? 'open' : 'closing'}
            inert={!open}
            aria-hidden={!open || undefined}
            style={{
              ...appearance,
              height: measured ? geometry.height : undefined,
              transformOrigin: 'var(--radix-popover-content-transform-origin)',
            }}
          >
            <div ref={body} className="flow-root">
              {children}
            </div>
          </animated.div>
        </PopoverPrimitive.Content>
      </>
    </PopoverPrimitive.Portal>
  )
})

export { Popover, PopoverAnchor, PopoverTrigger, PopoverContent }
