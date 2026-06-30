import { cn } from '@/lib/utils'
import { Children, type ReactNode, useRef } from 'react'

type DecisionModelingCarouselProps = {
  children: ReactNode
  hidden?: boolean
  ariaLabel?: string
}

export function DecisionModelingCarousel({
  children,
  hidden = false,
  ariaLabel = 'Decision modeling feature cards',
}: DecisionModelingCarouselProps) {
  const scrollerRef = useRef<HTMLDivElement | null>(null)
  const carouselGutter = 'max(24px, calc(50% - 600px))'
  const cardWidth = 'min(1200px, calc(100vw - 48px))'

  return (
    <div
      className={cn(
        'relative left-1/2 mt-12 w-screen -translate-x-1/2 overflow-hidden',
        hidden && 'hidden'
      )}
      aria-hidden={hidden}
    >
      <div
        ref={scrollerRef}
        className="overflow-x-auto scroll-smooth snap-x snap-mandatory overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        style={{ scrollPaddingInline: carouselGutter }}
        aria-label={ariaLabel}
      >
        <ul className="grid grid-flow-col gap-5 pb-12" style={{ paddingInline: carouselGutter }}>
          {Children.map(children, (child) => (
            <li data-trip-card className="h-full snap-start" style={{ width: cardWidth }}>
              {child}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
