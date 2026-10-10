import vestryLogoUrl from '@/assets/icons/vestry-logo.svg'
import { cn } from '@/lib/utils'
import type { CSSProperties } from 'react'

const logoMaskStyle = {
  maskImage: `url("${vestryLogoUrl}")`,
  maskPosition: 'center',
  maskRepeat: 'no-repeat',
  maskSize: 'contain',
} satisfies CSSProperties

export function VestryLogoShimmer({
  className,
  ariaLabel = 'Vestry is loading',
}: {
  className?: string
  ariaLabel?: string
}) {
  return (
    <span
      role="img"
      aria-label={ariaLabel}
      data-motion="logo-shimmer"
      className={cn(
        'relative inline-block size-7 shrink-0 overflow-hidden bg-current text-disabled [filter:drop-shadow(0_2px_3px_rgb(0_0_0_/_0.06))]',
        className
      )}
      style={logoMaskStyle}
    >
      <span
        aria-hidden
        className="vestry-logo-shimmer-band absolute inset-y-0 left-0 w-[58%] bg-[linear-gradient(100deg,transparent_0%,rgb(255_255_255_/_0.12)_24%,rgb(255_255_255_/_0.94)_50%,rgb(255_255_255_/_0.12)_76%,transparent_100%)]"
      />
      <style>
        {`
          .vestry-logo-shimmer-band {
            animation: vestry-logo-shimmer 1700ms cubic-bezier(0.4, 0, 0.2, 1) infinite;
            transform: translateX(-125%);
            will-change: transform;
          }

          @keyframes vestry-logo-shimmer {
            0%, 12% { transform: translateX(-125%); }
            76%, 100% { transform: translateX(300%); }
          }

          @media (prefers-reduced-motion: reduce) {
            .vestry-logo-shimmer-band {
              animation: none;
              opacity: 0;
            }
          }
        `}
      </style>
    </span>
  )
}
