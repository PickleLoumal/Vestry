import { Slot } from '@radix-ui/react-slot'
import { type VariantProps, cva } from 'class-variance-authority'
import { AnimatePresence, animate, motion, useReducedMotion } from 'motion/react'
import * as React from 'react'
import './button-surface.css'

import { cn } from '@/lib/utils'

/** Canonical Vestry button: native/Slot semantics with the recovered action surface. */
const buttonVariants = cva(
  "group/button inline-flex shrink-0 items-center justify-center rounded-lg border border-transparent bg-clip-padding text-sm font-medium whitespace-nowrap transition-[background-color,border-color,color,box-shadow,opacity,transform] outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default:
          'vestry-action-button relative overflow-hidden bg-primary text-primary-foreground transition-[background,color,box-shadow,opacity]',
        outline:
          'border-border bg-background hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:border-input dark:bg-input/30 dark:hover:bg-input/50',
        secondary:
          'bg-secondary text-secondary-foreground hover:bg-secondary/80 aria-expanded:bg-secondary aria-expanded:text-secondary-foreground',
        ghost:
          'hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:hover:bg-muted/50',
        destructive:
          'bg-destructive/10 text-destructive hover:bg-destructive/20 focus-visible:border-destructive/40 focus-visible:ring-destructive/20 dark:bg-destructive/20 dark:hover:bg-destructive/30 dark:focus-visible:ring-destructive/40',
        link: 'text-primary underline-offset-4 hover:underline',
      },
      size: {
        default:
          'h-8 gap-1.5 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2',
        xs: "h-6 gap-1 rounded-[min(var(--radius-md),10px)] px-2 text-xs in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3",
        sm: "h-7 gap-1 rounded-[min(var(--radius-md),12px)] px-2.5 text-[0.8rem] in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3.5",
        lg: 'h-9 gap-1.5 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2',
        icon: 'size-8',
        'icon-xs':
          "size-6 rounded-[min(var(--radius-md),10px)] in-data-[slot=button-group]:rounded-lg [&_svg:not([class*='size-'])]:size-3",
        'icon-sm':
          'size-7 rounded-[min(var(--radius-md),12px)] in-data-[slot=button-group]:rounded-lg',
        'icon-lg': 'size-9',
      },
    },
    compoundVariants: [
      { variant: 'default', className: 'rounded-full border-0' },
      {
        variant: ['outline', 'secondary', 'ghost', 'destructive', 'link'],
        className: 'active:not-aria-[haspopup]:scale-[0.96]',
      },
    ],
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
  /** Reuse action-button motion without changing the visual variant. */
  actionMotion?: boolean
  tone?: 'primary' | 'dark' | 'light' | 'green' | 'cream' | 'red' | 'steel' | 'gold' | 'silver'
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      className,
      variant = 'default',
      size,
      tone = 'primary',
      asChild = false,
      actionMotion,
      children,
      onPointerEnter,
      onPointerLeave,
      onPointerDown,
      onPointerUp,
      onPointerCancel,
      onBlur,
      onKeyDown,
      onKeyUp,
      ...props
    },
    ref
  ) => {
    const reduceMotion = useReducedMotion()
    const action = variant === 'default'
    const animateInteraction = actionMotion ?? action
    const Comp = asChild ? Slot : 'button'
    const label =
      action && !asChild && (typeof children === 'string' || typeof children === 'number')
        ? String(children)
        : null
    const move = (element: HTMLElement, y: number, scale = 1) => {
      if (!animateInteraction || props.disabled || reduceMotion) return
      void animate(element, { y, scale }, { type: 'spring', stiffness: 400, damping: 30 })
    }
    return (
      <Comp
        {...props}
        className={cn(
          buttonVariants({ variant, size }),
          animateInteraction && 'active:not-aria-[haspopup]:scale-100',
          className
        )}
        data-action-tone={action ? tone : undefined}
        aria-label={props['aria-label'] ?? label ?? undefined}
        ref={ref}
        onPointerEnter={(event) => {
          onPointerEnter?.(event)
          if (!event.defaultPrevented && event.pointerType !== 'touch')
            move(event.currentTarget, -1)
        }}
        onPointerLeave={(event) => {
          onPointerLeave?.(event)
          move(event.currentTarget, 0)
        }}
        onPointerDown={(event) => {
          onPointerDown?.(event)
          if (!event.defaultPrevented && event.button === 0) move(event.currentTarget, 0.5, 0.99)
        }}
        onPointerUp={(event) => {
          onPointerUp?.(event)
          move(event.currentTarget, event.pointerType === 'touch' ? 0 : -1)
        }}
        onPointerCancel={(event) => {
          onPointerCancel?.(event)
          move(event.currentTarget, 0)
        }}
        onKeyDown={(event) => {
          onKeyDown?.(event)
          if (!event.defaultPrevented && (event.key === 'Enter' || event.key === ' '))
            move(event.currentTarget, 0.5, 0.99)
        }}
        onKeyUp={(event) => {
          onKeyUp?.(event)
          if (event.key === 'Enter' || event.key === ' ') move(event.currentTarget, 0)
        }}
        onBlur={(event) => {
          onBlur?.(event)
          move(event.currentTarget, 0)
        }}
      >
        {label == null ? (
          children
        ) : (
          <span aria-hidden="true" className="relative inline-flex items-center justify-center">
            <AnimatePresence initial={false}>
              <motion.span
                key={label}
                className="absolute whitespace-nowrap"
                initial={{ opacity: 0, y: reduceMotion ? 0 : 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: reduceMotion ? 0 : -12 }}
                transition={{
                  duration: reduceMotion ? 0 : 0.14,
                  ease: [0.4, 0, 0.2, 1],
                  opacity: { duration: reduceMotion ? 0 : 0.08, ease: 'easeOut' },
                }}
              >
                {label}
              </motion.span>
            </AnimatePresence>
            <span className="vestry-action-label-size invisible" data-button-label={label} />
          </span>
        )}
      </Comp>
    )
  }
)
Button.displayName = 'Button'

export { Button, buttonVariants }
