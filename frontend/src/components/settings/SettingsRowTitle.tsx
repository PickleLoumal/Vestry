import { cn } from '@/lib/utils'
import type { ComponentPropsWithoutRef, ReactNode } from 'react'

type SettingsRowTitleProps = ComponentPropsWithoutRef<'h2'> & {
  as?: 'h2' | 'h3'
  description?: ReactNode
  icon?: ReactNode
}

export function SettingsRowTitle({
  as: Component = 'h2',
  className,
  description,
  icon,
  children,
  ...props
}: SettingsRowTitleProps) {
  return (
    <div className="min-w-0">
      <Component
        className={cn('flex items-center gap-2 vestry-type-normal text-foreground', className)}
        {...props}
      >
        {icon && (
          <span className="shrink-0 text-muted-foreground" aria-hidden>
            {icon}
          </span>
        )}
        <span>{children}</span>
      </Component>
      {description && <p className="mt-1 text-sm leading-5 text-muted-foreground">{description}</p>}
    </div>
  )
}
