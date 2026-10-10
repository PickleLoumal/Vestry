import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { InformationCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ComponentPropsWithoutRef, ReactNode } from 'react'

type SettingsRowTitleProps = ComponentPropsWithoutRef<'h2'> & {
  as?: 'h2' | 'h3'
  description?: ReactNode
}

export function SettingsRowTitle({
  as: Component = 'h2',
  className,
  description,
  children,
  ...props
}: SettingsRowTitleProps) {
  return (
    <Component
      className={cn(
        'inline-flex items-center gap-1 text-sm font-normal tracking-[-0.02em] text-foreground',
        className
      )}
      {...props}
    >
      <span>{children}</span>
      {description ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`More information about ${String(children)}`}
              className="inline-flex size-4 shrink-0 cursor-help items-center justify-center rounded-full text-disabled transition-colors hover:text-secondary-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-foreground/10"
            >
              <HugeiconsIcon
                icon={InformationCircleIcon}
                size={12}
                strokeWidth={1.7}
                aria-hidden
              />
            </button>
          </TooltipTrigger>
          <TooltipContent
            side="top"
            align="start"
            className="max-w-[280px] whitespace-normal rounded-lg border border-border/80 bg-background px-2.5 py-1.5 text-[12px] font-normal leading-relaxed text-strong shadow-[0_6px_18px_-10px_rgba(0,0,0,calc(0.24*var(--shadow-strength))),0_1px_5px_-3px_rgba(0,0,0,calc(0.16*var(--shadow-strength)))]"
          >
            {description}
          </TooltipContent>
        </Tooltip>
      ) : null}
    </Component>
  )
}
