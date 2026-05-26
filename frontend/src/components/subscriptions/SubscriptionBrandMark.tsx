import { cn } from '@/lib/utils'
import { useMemo, useState } from 'react'
import { getSubscriptionBrandIconUrl } from './brandIcons'
import { getBrandTone, getMonogram } from './utils'

interface SubscriptionBrandMarkProps {
  name: string
  size?: 'sm' | 'md' | 'lg'
  dimmed?: boolean
  className?: string
}

const SIZE_MAP = {
  sm: { box: 'h-8 w-8 text-[10px]', icon: 'h-5 w-5', radius: 'rounded-md' },
  md: { box: 'h-10 w-10 text-xs', icon: 'h-6 w-6', radius: 'rounded-lg' },
  lg: { box: 'h-12 w-12 text-sm', icon: 'h-7 w-7', radius: 'rounded-lg' },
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
  const iconUrl = useMemo(() => getSubscriptionBrandIconUrl(name), [name])
  const [failedIconUrl, setFailedIconUrl] = useState<string | null>(null)
  const shouldShowIcon = iconUrl !== null && failedIconUrl !== iconUrl

  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center font-medium tabular-nums',
        'overflow-hidden tracking-[0.04em] ring-1 ring-inset transition-opacity duration-200',
        dims.box,
        dims.radius,
        dimmed && 'opacity-50',
        className
      )}
      style={{
        backgroundColor: shouldShowIcon ? '#ffffff' : tone.bg,
        color: tone.ink,
        // @ts-expect-error CSS custom prop for ring color
        '--tw-ring-color': shouldShowIcon ? 'rgb(228 228 231 / 0.8)' : tone.ring,
      }}
    >
      {shouldShowIcon ? (
        <img
          src={iconUrl}
          alt=""
          loading="lazy"
          decoding="async"
          className={cn('object-contain', dims.icon)}
          onError={() => setFailedIconUrl(iconUrl)}
        />
      ) : (
        monogram
      )}
    </span>
  )
}
