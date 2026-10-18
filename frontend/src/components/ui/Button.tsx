import { Slot } from '@radix-ui/react-slot'
import { type VariantProps, cva } from 'class-variance-authority'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import * as React from 'react'
import './button-surface.css'
import './press-feedback.css'

import { cn } from '@/lib/utils'

/** Workspace creation actions match the journal's Add transaction control. */
export const workspaceAddButtonClassName =
  'vestry-workspace-add-button inline-flex h-7 items-center gap-1.5 rounded-[8px] supports-[corner-shape:squircle]:rounded-[8px] supports-[corner-shape:squircle]:[corner-shape:round] border border-border bg-background px-2.5 text-[12px] font-medium tracking-[-0.01em] text-strong shadow-none transition-colors hover:bg-surface-soft hover:text-strong dark:border-transparent dark:bg-control dark:hover:bg-control-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong'

/** Shared flat action button; compact default matches the original timezone dialog. */
const buttonVariants = cva(
  "vestry-button group/button inline-flex shrink-0 items-center justify-center rounded-lg supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] supports-[corner-shape:squircle]:[corner-shape:squircle] border border-transparent bg-clip-padding text-sm font-normal whitespace-nowrap transition-[background-color,border-color,color,box-shadow,opacity] outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-']):not([data-vestry-icon])]:size-4",
  {
    variants: {
      variant: {
        default:
          'vestry-action-button relative overflow-hidden bg-primary text-primary-foreground transition-[background-color,color,opacity]',
        outline:
          'border-border bg-background hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:border-transparent dark:bg-control dark:hover:bg-control-hover dark:aria-expanded:bg-control-hover',
        secondary:
          'bg-secondary text-secondary-foreground hover:bg-secondary/80 aria-expanded:bg-secondary aria-expanded:text-secondary-foreground',
        ghost:
          'hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:hover:bg-muted/50',
        destructive:
          'bg-destructive/10 text-destructive hover:bg-destructive/20 focus-visible:border-destructive/40 focus-visible:ring-destructive/20 dark:bg-destructive/20 dark:hover:bg-destructive/30 dark:focus-visible:ring-destructive/40',
        link: 'text-primary-ink underline-offset-4 hover:underline',
      },
      size: {
        default:
          'h-8 gap-1.5 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2',
        xs: "h-6 gap-1 rounded-[min(var(--radius-md),10px)] supports-[corner-shape:squircle]:rounded-[calc(min(var(--radius-md),10px)*1.8)] px-2 text-xs in-data-[slot=button-group]:rounded-lg in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-']):not([data-vestry-icon])]:size-3",
        sm: "h-7 gap-1 rounded-[min(var(--radius-md),12px)] supports-[corner-shape:squircle]:rounded-[calc(min(var(--radius-md),12px)*1.8)] px-2.5 text-[0.8rem] in-data-[slot=button-group]:rounded-lg in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-']):not([data-vestry-icon])]:size-3.5",
        lg: 'h-9 gap-1.5 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2',
        icon: 'size-8',
        'icon-xs':
          "size-6 rounded-[min(var(--radius-md),10px)] supports-[corner-shape:squircle]:rounded-[calc(min(var(--radius-md),10px)*1.8)] in-data-[slot=button-group]:rounded-lg in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)] [&_svg:not([class*='size-']):not([data-vestry-icon])]:size-3",
        'icon-sm':
          'size-7 rounded-[min(var(--radius-md),12px)] supports-[corner-shape:squircle]:rounded-[calc(min(var(--radius-md),12px)*1.8)] in-data-[slot=button-group]:rounded-lg in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[calc(var(--radius-lg)*1.8)]',
        'icon-lg': 'size-9',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'sm',
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
  /** Keep controls still when movement would distract from precision input. */
  static?: boolean
  tone?: 'primary' | 'dark' | 'light' | 'green' | 'cream' | 'red' | 'steel' | 'gold' | 'silver'
}

const plainTextLabel = (children: React.ReactNode): string | null =>
  typeof children === 'string' || typeof children === 'number' ? String(children) : null

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      className,
      variant = 'default',
      size,
      tone = 'primary',
      asChild = false,
      static: isStatic = false,
      children,
      ...props
    },
    ref
  ) => {
    const reduceMotion = useReducedMotion()
    const action = variant === 'default'
    const Comp = asChild ? Slot : 'button'
    const label = action && !asChild ? plainTextLabel(children) : null
    return (
      <Comp
        {...props}
        className={cn(
          buttonVariants({ variant, size }),
          !isStatic && !asChild && variant !== 'link' && 'vestry-press-feedback',
          className
        )}
        data-action-tone={action ? tone : undefined}
        aria-label={props['aria-label'] ?? label ?? undefined}
        ref={ref}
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
