import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import type { CSSProperties } from 'react'

const DIGIT_SPRING = {
  type: 'spring',
  stiffness: 700,
  damping: 30,
  mass: 0.37,
} as const
const DIGIT_INITIAL = {
  opacity: 0,
  scale: 0.62,
  rotateX: -26,
  y: 8,
  filter: 'blur(6px)',
} as const
const DIGIT_ANIMATE = {
  opacity: 1,
  scale: 1,
  rotateX: 0,
  y: 0,
  filter: 'blur(0px)',
} as const
const DIGIT_EXIT = {
  opacity: 0,
  scale: 0.84,
  rotateX: 20,
  y: -6,
  filter: 'blur(4px)',
} as const
const SEPARATOR_INITIAL = {
  opacity: 0,
  filter: 'blur(1.5px)',
} as const
const SEPARATOR_ANIMATE = {
  opacity: 1,
  filter: 'blur(0px)',
} as const
const SEPARATOR_EXIT = {
  opacity: 0,
  filter: 'blur(1.5px)',
} as const
const SEPARATOR_TRANSITION = {
  duration: 0.18,
  ease: 'easeOut',
} as const
export const DIGIT_LAYOUT_SPRING = {
  type: 'spring',
  stiffness: 1150,
  damping: 44,
  mass: 0.4,
} as const
function paymentCharacterKeys(e: string) {
  const t = e.indexOf('.')
  const n = t === -1 ? e.length : t
  const r = []
  let i = 0
  let a = 0
  for (let t = 0; t < e.length; t++) {
    const o = e.charAt(t)
    if (o === ',') {
      let i = 0
      for (let r = t + 1; r < n; r++) e.charAt(r) !== ',' && i++
      r.push({
        ch: o,
        key: `comma-${i}`,
        sep: true,
      })
    } else
      o === '.'
        ? r.push({
            ch: o,
            key: 'dot',
            sep: true,
          })
        : t < n
          ? r.push({
              ch: o,
              key: `int-${i++}-${o}`,
              sep: false,
            })
          : r.push({
              ch: o,
              key: `dec-${a++}-${o}`,
              sep: false,
            })
  }
  return r
}

/** Canonical digit animation shared by money inputs and live amount previews. */
export function AnimatedAmountCharacters({ text, style }: { text: string; style?: CSSProperties }) {
  return (
    <MotionConfig reducedMotion="user">
      <AnimatePresence initial={false} mode={'popLayout'}>
        {paymentCharacterKeys(text).map((e) => (
          <motion.span
            layout={true}
            initial={e.sep ? SEPARATOR_INITIAL : DIGIT_INITIAL}
            animate={e.sep ? SEPARATOR_ANIMATE : DIGIT_ANIMATE}
            exit={e.sep ? SEPARATOR_EXIT : DIGIT_EXIT}
            transition={
              e.sep
                ? {
                    ...SEPARATOR_TRANSITION,
                    layout: DIGIT_LAYOUT_SPRING,
                  }
                : {
                    ...DIGIT_SPRING,
                    opacity: {
                      duration: 0.1,
                    },
                    filter: {
                      duration: 0.18,
                    },
                    layout: DIGIT_LAYOUT_SPRING,
                  }
            }
            style={{
              ...style,
              color: 'inherit',
            }}
            key={e.key}
          >
            {e.ch}
          </motion.span>
        ))}
      </AnimatePresence>
    </MotionConfig>
  )
}
