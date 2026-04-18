import { cn } from '@/lib/utils'
import { getBrandTone, getMonogram } from './utils'

interface SubscriptionBrandMarkProps {
  name: string
  size?: 'sm' | 'md' | 'lg'
  dimmed?: boolean
  className?: string
}

const SIZE_MAP = {
  sm: { box: 'h-8 w-8 text-[10px]', radius: 'rounded-md' },
  md: { box: 'h-10 w-10 text-xs', radius: 'rounded-lg' },
  lg: { box: 'h-12 w-12 text-sm', radius: 'rounded-lg' },
} as const

export function SubscriptionBrandMark({
  name,
  size = 'md',
  dimmed = false,
  className,
}: SubscriptionBrandMarkProps) {
  const tone = getBrandTone(name)
  const monogram = getMonogram(name)
  const dims = SIZE_MAP[size]

  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center font-medium tabular-nums',
        'tracking-[0.04em] ring-1 ring-inset transition-opacity duration-200',
        dims.box,
        dims.radius,
        dimmed && 'opacity-50',
        className
      )}
      style={{
        backgroundColor: tone.bg,
        color: tone.ink,
        // @ts-expect-error CSS custom prop for ring color
        '--tw-ring-color': tone.ring,
      }}
    >
      {monogram}
    </span>
  )
}
