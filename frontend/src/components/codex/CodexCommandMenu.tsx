import { cn } from '@/lib/utils'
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

type CodexCommandMenuProps = ComponentPropsWithoutRef<'div'> & {
  maxHeight?: number
}

/**
 * Codex desktop's composer-autocomplete surface. It is intentionally separate
 * from dialog command palettes: this variant anchors to the composer, opens
 * above it, and uses one full-width column of compact suggestion rows.
 */
export const CodexCommandMenu = forwardRef<HTMLDivElement, CodexCommandMenuProps>(
  ({ className, maxHeight = CODEX_COMMAND_MENU_MAX_HEIGHT_PX, style, ...props }, ref) => {
    const menuStyle = {
      ...style,
      '--codex-command-menu-max-height': `${maxHeight}px`,
    } as CSSProperties

    return (
      <div
        ref={ref}
        role="listbox"
        tabIndex={-1}
        className={cn(
          'flex w-full flex-col overflow-hidden rounded-[20px] border border-transparent bg-white/90 p-1 text-sm text-zinc-900 shadow-[0_1px_2px_rgba(0,0,0,0.024),0_0_0_1px_rgba(0,0,0,0.036)] backdrop-blur-sm',
          className
        )}
        style={menuStyle}
        {...props}
      />
    )
  }
)

CodexCommandMenu.displayName = 'CodexCommandMenu'

export const CodexCommandMenuList = forwardRef<HTMLDivElement, ComponentPropsWithoutRef<'div'>>(
  ({ className, ...props }, ref) => (
    <div
      ref={ref}
      className={cn(
        'flex max-h-[var(--codex-command-menu-max-height)] flex-col overflow-y-auto overflow-x-hidden [scrollbar-width:none] [&::-webkit-scrollbar]:hidden',
        className
      )}
      {...props}
    />
  )
)

CodexCommandMenuList.displayName = 'CodexCommandMenuList'

export type CodexCommandMenuItemProps = Omit<
  ComponentPropsWithoutRef<'button'>,
  'children' | 'title'
> & {
  icon: ReactNode
  title: ReactNode
  description?: ReactNode
  descriptionClassName?: string
  secondaryContent?: ReactNode
  selected?: boolean
}

export const CodexCommandMenuItem = forwardRef<HTMLButtonElement, CodexCommandMenuItemProps>(
  (
    {
      className,
      icon,
      title,
      description,
      descriptionClassName,
      secondaryContent,
      selected = false,
      disabled = false,
      onMouseDown,
      ...props
    },
    ref
  ) => {
    const itemRef = useRef<HTMLButtonElement>(null)
    useImperativeHandle(ref, () => itemRef.current as HTMLButtonElement)

    useEffect(() => {
      if (selected) itemRef.current?.scrollIntoView?.({ block: 'nearest' })
    }, [selected])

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
        disabled={disabled}
        onMouseDown={preventComposerBlur}
        className={cn(
          'flex min-h-7 w-full shrink-0 cursor-default flex-col overflow-hidden rounded-2xl px-2 py-1.5 text-left text-[13px] font-normal leading-4 text-zinc-700 opacity-75 outline-none',
          'hover:bg-zinc-100/90 hover:text-zinc-900 hover:opacity-100 focus-visible:bg-zinc-100/90 focus-visible:text-zinc-900 focus-visible:opacity-100',
          selected && 'bg-zinc-100/90 text-zinc-900 opacity-100',
          disabled && 'pointer-events-none opacity-25',
          className
        )}
        {...props}
      >
        <span className="flex w-full items-center gap-2">
          <span
            className="flex size-4 shrink-0 items-center justify-center [&_svg]:size-4 [&_svg]:stroke-[1.65]"
            aria-hidden
          >
            {icon}
          </span>
          <span className={cn('min-w-0 truncate', description != null && 'max-w-[60%] shrink-0')}>
            {title}
          </span>
          {description != null ? (
            <span
              className={cn(
                'min-w-0 flex-1 truncate text-right text-[13px] text-zinc-400',
                descriptionClassName
              )}
            >
              {description}
            </span>
          ) : null}
        </span>
        {secondaryContent != null ? (
          <span className="mt-1 min-w-0 pl-6 text-xs text-zinc-400">{secondaryContent}</span>
        ) : null}
      </button>
    )
  }
)

CodexCommandMenuItem.displayName = 'CodexCommandMenuItem'
