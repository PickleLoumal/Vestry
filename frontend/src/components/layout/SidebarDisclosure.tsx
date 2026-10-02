import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { AnimatePresence, motion } from 'motion/react'
import type { ReactNode } from 'react'

/** Keep exiting content measurable, but immediately remove it from keyboard navigation. */
export function SidebarDisclosure({
  children,
  id,
  open,
}: {
  children: ReactNode
  id?: string
  open: boolean
}) {
  const reduceMotion = usePrefersReducedMotion()
  return (
    <div id={id} aria-hidden={!open || undefined} inert={!open}>
      <AnimatePresence initial={false}>
        {open ? (
          <motion.div
            key="content"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: reduceMotion ? 0 : 0.2, ease: [0.2, 0, 0, 1] }}
            className="overflow-hidden"
          >
            {children}
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
}
