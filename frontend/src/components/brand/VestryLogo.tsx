import vestryLogoUrl from '@/assets/icons/vestry-logo.svg'
import { cn } from '@/lib/utils'

export function VestryLogo({
  className,
  imageClassName,
  variant = 'default',
}: {
  className?: string
  imageClassName?: string
  variant?: 'default' | 'muted'
}) {
  if (variant === 'muted') {
    return (
      <span className={cn('inline-flex items-center justify-center overflow-hidden', className)}>
        <img
          src={vestryLogoUrl}
          alt=""
          draggable={false}
          className={cn(
            'block size-full object-contain opacity-55 grayscale brightness-[1.55] contrast-[0.24]',
            imageClassName
          )}
        />
      </span>
    )
  }

  return (
    <span className={cn('inline-flex items-center justify-center overflow-hidden', className)}>
      <img
        src={vestryLogoUrl}
        alt=""
        draggable={false}
        className={cn('block size-full object-contain', imageClassName)}
      />
    </span>
  )
}
