import { motion, useReducedMotion } from 'framer-motion'
import { cn } from '@/lib/utils'

export function UploadCardIllustration({
  expanded,
  animateOnMount = false,
  variant = 'card',
}: {
  expanded: boolean
  animateOnMount?: boolean
  variant?: 'card' | 'file'
}) {
  const reducedMotion = useReducedMotion()
  return (
    <span
      aria-hidden
      data-card-upload-stack
      data-expanded={expanded}
      className="pointer-events-none relative block h-32 w-56"
    >
      {(variant === 'file' ? [0] : [-1, 1, 0]).map((side) => (
        <motion.span
          key={side}
          initial={
            animateOnMount && !reducedMotion
              ? {
                  x: side * 28,
                  y: variant === 'file' ? 24 : side === 0 ? 14 : side === -1 ? -8 : -16,
                  rotate: variant === 'file' ? -8 : side === 0 ? -3 : side === -1 ? -12 : 8,
                  scale: variant === 'file' ? 0.94 : side === 0 ? 1 : 0.94,
                }
              : false
          }
          animate={{
            x: side * (expanded ? 44 : 28),
            y: side === 0 ? 14 : side === -1 ? (expanded ? -12 : -8) : expanded ? -20 : -16,
            rotate: side === 0 ? -3 : side === -1 ? (expanded ? -20 : -12) : expanded ? 14 : 8,
            scale: side === 0 ? 1 : 0.94,
          }}
          transition={
            reducedMotion ? { duration: 0 } : { type: 'spring', stiffness: 260, damping: 24 }
          }
          style={{
            transformOrigin: '50% 50%',
            zIndex: side === 0 ? 3 : side === -1 ? 1 : 2,
          }}
          className={cn(
            'absolute top-1/2 left-1/2 overflow-hidden border border-border/80 bg-gradient-to-br from-background to-muted shadow-[0_2px_4px_rgba(15,23,42,0.04),0_8px_16px_rgba(15,23,42,0.06)]',
            variant === 'file'
              ? '-mt-14 -ml-10 h-28 w-20 rounded-[6px]'
              : '-mt-10 -ml-16 aspect-[1.586] w-32 rounded-[10px]'
          )}
        >
          {variant === 'file' ? (
            <>
              <span className="absolute right-0 top-0 size-4 rounded-bl-[4px] border-b border-l border-border-strong/50 bg-surface-pressed/60" />
              <span className="absolute left-3 top-6 h-1 w-7 rounded-full bg-surface-strong/80" />
              <span className="absolute inset-x-3 top-10 flex flex-col gap-2">
                {[0, 1, 2, 3].map((line) => (
                  <span
                    key={line}
                    className={cn('h-0.5 rounded-full bg-surface-strong/60', line === 3 && 'w-2/3')}
                  />
                ))}
              </span>
            </>
          ) : (
            <>
              <span className="absolute top-4 left-4 h-3 w-4 rounded-[3px] border border-border-strong/50 bg-gradient-to-br from-muted to-surface-pressed/60">
                <span className="absolute inset-x-0 top-1/2 h-px bg-surface-strong/50" />
                <span className="absolute inset-y-0 left-1/2 w-px bg-surface-strong/50" />
              </span>
              <span className="absolute top-4 right-4 h-1 w-5 rounded-full bg-surface-pressed/80" />
              <span className="absolute bottom-4 left-4 flex gap-1.5">
                {[0, 1, 2, 3].map((segment) => (
                  <span key={segment} className="h-0.5 w-3.5 rounded-full bg-surface-strong/70" />
                ))}
              </span>
            </>
          )}
        </motion.span>
      ))}
    </span>
  )
}
