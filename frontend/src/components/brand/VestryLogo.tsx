import vestryLogoUrl from '@/assets/icons/vestry-logo.svg'
import vestryLogoRoundedUrl from '@/assets/icons/vestry-logo-rounded.svg'
import { cn } from '@/lib/utils'

const TONE_CLASS = {
  default: '',
  muted: 'opacity-55 grayscale brightness-[1.55] contrast-[0.24]',
  gray: 'opacity-70 grayscale brightness-[1.2] contrast-[0.45]',
} as const

export function VestryLogo({
  className,
  imageClassName,
  variant = 'default',
  shape = 'default',
}: {
  className?: string
  imageClassName?: string
  variant?: keyof typeof TONE_CLASS
  /**
   * `rounded` — same five-path mark with filleted vertices
   * (`vestry-logo-rounded.svg`: matching stroke + round joins).
   */
  shape?: 'default' | 'rounded'
}) {
  const src = shape === 'rounded' ? vestryLogoRoundedUrl : vestryLogoUrl

  return (
    <span className={cn('inline-flex items-center justify-center overflow-hidden', className)}>
      <img
        src={src}
        alt=""
        draggable={false}
        className={cn('block size-full object-contain', TONE_CLASS[variant], imageClassName)}
      />
    </span>
  )
}
