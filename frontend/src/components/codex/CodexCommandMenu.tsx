import './CodexCommandMenu.css'
import { cn } from '@/lib/utils'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { motion, useIsPresent, type HTMLMotionProps } from 'motion/react'
import {
  type CSSProperties,
  type ComponentPropsWithoutRef,
  type MouseEvent,
  type ReactNode,
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
} from 'react'

export const CODEX_COMMAND_MENU_MAX_HEIGHT_PX = 320

type CodexCommandMenuProps = HTMLMotionProps<'div'> & {
  placement?: 'above' | 'below'
  maxHeight?: number
}

/**
 * Codex desktop's composer-autocomplete surface. It is intentionally separate
 * from dialog command palettes: this variant anchors to the composer, opens
 * above it, and uses one full-width column of compact suggestion rows.
 */
export const CodexCommandMenu = forwardRef<HTMLDivElement, CodexCommandMenuProps>(
  ({ className, maxHeight = CODEX_COMMAND_MENU_MAX_HEIGHT_PX, placement = 'below', style, ...props }, ref) => {
    const present = useIsPresent()
    const reduceMotion = usePrefersReducedMotion()
    const folded = { opacity: 0, transform: `translateY(${placement === 'above' ? 4 : -4}px) scale(0.985)` }
    const menuStyle = {
      ...style,
      transformOrigin: placement === 'above' ? 'left bottom' : 'left top',
      '--codex-command-menu-max-height': `${maxHeight}px`,
    } as CSSProperties

    return (
      <motion.div
        ref={ref}
        initial={reduceMotion ? false : folded}
        animate={{ opacity: 1, transform: 'translateY(0px) scale(1)' }}
        exit={{ ...folded, transition: { duration: reduceMotion ? 0 : 0.14, ease: 'easeOut' } }}
        transition={{ duration: reduceMotion ? 0 : 0.24, ease: [0.22, 0.68, 0.22, 1] }}
        aria-hidden={!present || undefined}
        inert={!present}
        role="listbox"
        tabIndex={-1}
        className={cn('relative codex-command-menu', className)}
        style={menuStyle}
        {...props}
      />
    )
  }
)

CodexCommandMenu.displayName = 'CodexCommandMenu'

export const CodexCommandMenuList = forwardRef<HTMLDivElement, ComponentPropsWithoutRef<'div'>>(
  ({ className, ...props }, ref) => (
    <div ref={ref} className={cn('codex-command-menu-list', className)} {...props} />
  )
)

CodexCommandMenuList.displayName = 'CodexCommandMenuList'

export type CodexCommandMenuItemProps = Omit<
  ComponentPropsWithoutRef<'button'>,
  'children' | 'title'
> & {
  icon: ReactNode
  iconClassName?: string
  title: ReactNode
  description?: ReactNode
  descriptionClassName?: string
  descriptionPosition?: 'adjacent' | 'trailing'
  secondaryContent?: ReactNode
  selected?: boolean
  scrollSelectedIntoView?: boolean
}

export const CodexCommandMenuItem = forwardRef<HTMLButtonElement, CodexCommandMenuItemProps>(
  (
    {
      className,
      icon,
      iconClassName,
      title,
      description,
      descriptionClassName,
      descriptionPosition = 'adjacent',
      secondaryContent,
      selected = false,
      scrollSelectedIntoView = true,
      disabled = false,
      onMouseDown,
      ...props
    },
    ref
  ) => {
    const itemRef = useRef<HTMLButtonElement>(null)
    useImperativeHandle(ref, () => itemRef.current as HTMLButtonElement)

    useEffect(() => {
      if (selected && scrollSelectedIntoView)
        itemRef.current?.scrollIntoView?.({ block: 'nearest' })
    }, [selected, scrollSelectedIntoView])

    const preventComposerBlur = (event: MouseEvent<HTMLButtonElement>) => {
      event.preventDefault()
      onMouseDown?.(event)
    }

    return (
      <button
        ref={itemRef}
        type="button"
        // biome-ignore lint/a11y/useSemanticElements: command suggestions must remain buttons while exposing listbox selection state.
        role="option"
        aria-selected={selected}
        tabIndex={-1}
        disabled={disabled}
        onMouseDown={preventComposerBlur}
        className={cn('codex-command-menu-item', className)}
        {...props}
      >
        <span data-menu-row-content="" className="flex w-full min-w-0 items-center gap-1.5">
          <span
            className={cn(
              'flex size-4 shrink-0 items-center justify-center [&_svg]:size-4',
              iconClassName
            )}
            aria-hidden
          >
            {icon}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex w-full min-w-0 items-center gap-2">
              <span
                className={cn(
                  'min-w-0 truncate',
                  description != null && descriptionPosition === 'adjacent' && 'shrink-0'
                )}
              >
                {title}
              </span>
              {description != null ? (
                <span
                  data-position={descriptionPosition}
                  className={cn(
                    'codex-command-menu-detail',
                    descriptionPosition === 'trailing' && 'ml-auto flex-1 text-right',
                    descriptionClassName
                  )}
                >
                  {description}
                </span>
              ) : null}
            </span>
            {secondaryContent != null ? (
              <span className="block min-w-0 truncate pt-0.5 text-xs text-subtle">
                {secondaryContent}
              </span>
            ) : null}
          </span>
        </span>
      </button>
    )
  }
)

CodexCommandMenuItem.displayName = 'CodexCommandMenuItem'
