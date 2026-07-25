import { Card } from '@/components/ui/Card'
import { SOFT_CARD_SURFACE_CLASS } from '@/components/ui/cardSurface'
import { cn } from '@/lib/utils'
import * as React from 'react'

export const VESTRY_CARD_SURFACE_CLASS = SOFT_CARD_SURFACE_CLASS

export const VestryCard = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof Card>
>(({ className, ...props }, ref) => (
  <Card ref={ref} className={cn(VESTRY_CARD_SURFACE_CLASS, className)} {...props} />
))

VestryCard.displayName = 'VestryCard'
