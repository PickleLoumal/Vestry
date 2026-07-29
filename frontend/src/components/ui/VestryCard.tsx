import { Card } from '@/components/ui/Card'
import { SOFT_CARD_SURFACE_CLASS } from '@/components/ui/cardSurface'
import { cn } from '@/lib/utils'
import * as React from 'react'

export const VESTRY_CARD_SURFACE_CLASS = SOFT_CARD_SURFACE_CLASS

const vestryCardPaddingClassNames = {
  default: '',
  md: 'p-4',
} as const

type VestryCardProps = React.ComponentPropsWithoutRef<typeof Card> & {
  padding?: keyof typeof vestryCardPaddingClassNames
}

export const VestryCard = React.forwardRef<HTMLDivElement, VestryCardProps>(
  ({ className, padding = 'default', ...props }, ref) => (
    <Card
      ref={ref}
      className={cn(VESTRY_CARD_SURFACE_CLASS, vestryCardPaddingClassNames[padding], className)}
      {...props}
    />
  )
)

VestryCard.displayName = 'VestryCard'
