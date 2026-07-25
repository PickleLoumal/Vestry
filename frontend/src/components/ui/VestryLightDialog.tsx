import { DialogContent } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import * as React from 'react'

export const VESTRY_LIGHT_DIALOG_OVERLAY_CLASS = 'bg-zinc-950/30 backdrop-blur-[1px]'

/**
 * Quiet, content-led dialog shell used by focused Vestry pickers and composers.
 * Radix remains the accessibility primitive; this component owns the lighter
 * overlay, motion, width, radius, and surface geometry.
 */
export const VestryLightDialogContent = React.forwardRef<
  React.ElementRef<typeof DialogContent>,
  React.ComponentPropsWithoutRef<typeof DialogContent>
>(
  (
    { className, motion = 'none', overlayClassName, ...props },
    ref
  ) => (
    <DialogContent
      ref={ref}
      motion={motion}
      overlayClassName={cn(VESTRY_LIGHT_DIALOG_OVERLAY_CLASS, overlayClassName)}
      className={cn('w-[min(92vw,760px)] max-w-none gap-0 rounded-[18px] p-0', className)}
      {...props}
    />
  )
)

VestryLightDialogContent.displayName = 'VestryLightDialogContent'
