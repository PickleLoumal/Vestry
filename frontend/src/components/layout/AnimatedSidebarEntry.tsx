import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { cn } from '@/lib/utils'
import { motion, useIsPresent } from 'motion/react'
import type { ReactNode } from 'react'

export function AnimatedSidebarRow({
  children,
  sessionId,
}: { children: ReactNode; sessionId?: string }) {
  const isPresent = useIsPresent()
  const reduceMotion = usePrefersReducedMotion()
  return (
    <motion.div
      data-session-row={sessionId}
      aria-hidden={!isPresent || undefined}
      inert={!isPresent}
      initial={{ height: 0, opacity: 0 }}
      animate={{ height: 30, opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reduceMotion ? 0 : 0.18, ease: [0.2, 0, 0, 1] }}
      className="shrink-0 overflow-hidden"
    >
      {children}
    </motion.div>
  )
}

export function AnimatedSidebarGroup({
  children,
  className,
}: { children: ReactNode; className?: string }) {
  const isPresent = useIsPresent()
  const reduceMotion = usePrefersReducedMotion()
  return (
    <motion.div
      aria-hidden={!isPresent || undefined}
      inert={!isPresent}
      initial={{ height: 0, opacity: 0 }}
      animate={{ height: 'auto', opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reduceMotion ? 0 : 0.18, ease: [0.2, 0, 0, 1] }}
      className={cn('overflow-hidden', className)}
    >
      {children}
    </motion.div>
  )
}
