import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export function DetailPropertyIcon({ icon, label }: { icon: ReactNode; label: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          data-detail-property-icon
          className="grid size-4 shrink-0 place-items-center text-subtle outline-none focus-visible:text-secondary-text"
          aria-label={`${label} property`}
          tabIndex={0}
        >
          {icon}
        </span>
      </TooltipTrigger>
      <TooltipContent side="left">{label}</TooltipContent>
    </Tooltip>
  )
}

/** Linear-style property row used by CSV review and Account detail sidebars. */
export function DetailPropertyRow({
  icon,
  iconTooltip,
  label,
  children,
  className,
}: {
  icon: ReactNode
  iconTooltip?: string
  label: string
  children: ReactNode
  className?: string
}) {
  const tooltipLabel = iconTooltip ?? label

  return (
    <div
      data-detail-property-row
      className={cn(
        'flex min-h-9 items-center gap-1.5 rounded-md text-[13px] text-strong',
        className
      )}
    >
      <DetailPropertyIcon icon={icon} label={tooltipLabel} />
      <dt className="sr-only">{label}</dt>
      <dd className="min-w-0 flex-1 break-words">{children}</dd>
    </div>
  )
}
