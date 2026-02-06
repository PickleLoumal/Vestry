/**
 * Landing page animation primitives.
 * Built on framer-motion. Swiss-style: restrained easing, generous timing.
 */

import {
  type ReactNode,
  type RefObject,
  useRef,
  useEffect,
  Children,
} from 'react'
import {
  motion,
  useScroll,
  useTransform,
  useInView,
  useMotionValue,
  animate,
  type MotionValue,
} from 'framer-motion'

// Shared easing — Swiss: smooth, never bouncy
const ease = [0.25, 0.1, 0.25, 1.0] as const

// ---------------------------------------------------------------------------
// 1. ScrollReveal — fade + translate on viewport enter
// ---------------------------------------------------------------------------

interface ScrollRevealProps {
  children: ReactNode
  delay?: number
  y?: number
  className?: string
}

export function ScrollReveal({
  children,
  delay = 0,
  y = 40,
  className,
}: ScrollRevealProps) {
  return (
    <motion.div
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-80px' }}
      transition={{ duration: 0.9, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// 2. TextReveal — word-by-word entrance animation
// ---------------------------------------------------------------------------

interface TextRevealProps {
  text: string
  className?: string
  delay?: number
}

export function TextReveal({ text, className, delay = 0 }: TextRevealProps) {
  const words = text.split(' ')
  return (
    <motion.span
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: '-50px' }}
      className={className}
    >
      {words.map((word, i) => (
        <motion.span
          key={`${word}-${i}`}
          variants={{
            hidden: { opacity: 0, y: 24, filter: 'blur(4px)' },
            visible: {
              opacity: 1,
              y: 0,
              filter: 'blur(0px)',
              transition: {
                duration: 0.6,
                delay: delay + i * 0.07,
                ease,
              },
            },
          }}
          className="inline-block mr-[0.3em]"
        >
          {word}
        </motion.span>
      ))}
    </motion.span>
  )
}

// ---------------------------------------------------------------------------
// 3. ScrollText — scroll-driven word opacity (Apple/Stripe style)
// ---------------------------------------------------------------------------

interface ScrollTextProps {
  text: string
  className?: string
}

export function ScrollText({ text, className }: ScrollTextProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({
    target: containerRef as RefObject<HTMLElement>,
    offset: ['start 0.9', 'start 0.15'],
  })
  const words = text.split(' ')

  return (
    <div ref={containerRef} className={className}>
      {words.map((word, i) => {
        const start = i / words.length
        const end = start + 1.5 / words.length
        return (
          <ScrollWord
            key={`${word}-${i}`}
            word={word}
            range={[start, Math.min(end, 1)]}
            progress={scrollYProgress}
          />
        )
      })}
    </div>
  )
}

function ScrollWord({
  word,
  range,
  progress,
}: {
  word: string
  range: [number, number]
  progress: MotionValue<number>
}) {
  const opacity = useTransform(progress, range, [0.08, 1])
  return (
    <motion.span
      style={{ opacity }}
      className="inline-block mr-[0.3em] will-change-[opacity]"
    >
      {word}
    </motion.span>
  )
}

// ---------------------------------------------------------------------------
// 4. Counter — animated number counting on viewport enter
// ---------------------------------------------------------------------------

interface CounterProps {
  value: number
  decimals?: number
  suffix?: string
  className?: string
  duration?: number
}

export function Counter({
  value,
  decimals = 0,
  suffix = '',
  className,
  duration = 2,
}: CounterProps) {
  const ref = useRef<HTMLSpanElement>(null)
  const isInView = useInView(ref, { once: true })
  const count = useMotionValue(0)
  const display = useTransform(count, (v) => v.toFixed(decimals))

  useEffect(() => {
    if (isInView) {
      animate(count, value, { duration, ease: [0.25, 0.1, 0.25, 1] })
    }
  }, [isInView, count, value, duration])

  return (
    <span ref={ref} className={className}>
      <motion.span>{display}</motion.span>
      {suffix}
    </span>
  )
}

// ---------------------------------------------------------------------------
// 5. StaggerReveal — children stagger in on viewport enter
// ---------------------------------------------------------------------------

interface StaggerRevealProps {
  children: ReactNode
  staggerDelay?: number
  className?: string
}

export function StaggerReveal({
  children,
  staggerDelay = 0.1,
  className,
}: StaggerRevealProps) {
  return (
    <motion.div
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: '-50px' }}
      variants={{
        visible: { transition: { staggerChildren: staggerDelay } },
        hidden: {},
      }}
      className={className}
    >
      {Children.map(children, (child) => (
        <motion.div
          variants={{
            hidden: { opacity: 0, y: 30 },
            visible: {
              opacity: 1,
              y: 0,
              transition: { duration: 0.7, ease },
            },
          }}
        >
          {child}
        </motion.div>
      ))}
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// 6. FadeInScale — fade in with subtle scale-up
// ---------------------------------------------------------------------------

export function FadeInScale({
  children,
  delay = 0,
  className,
}: {
  children: ReactNode
  delay?: number
  className?: string
}) {
  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.96 }}
      whileInView={{ opacity: 1, scale: 1 }}
      viewport={{ once: true, margin: '-80px' }}
      transition={{ duration: 1.2, delay, ease }}
      className={className}
    >
      {children}
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// 7. Parallax — scroll-based vertical offset
// ---------------------------------------------------------------------------

export function Parallax({
  children,
  speed = 50,
  className,
}: {
  children: ReactNode
  speed?: number
  className?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({
    target: ref as RefObject<HTMLElement>,
    offset: ['start end', 'end start'],
  })
  const y = useTransform(scrollYProgress, [0, 1], [0, speed])

  return (
    <motion.div ref={ref} style={{ y }} className={className}>
      {children}
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// 8. BlurText — character-level blur-in entrance (reactbits-style)
// ---------------------------------------------------------------------------

interface BlurTextProps {
  text: string
  className?: string
  delay?: number
  /** Animate per 'word' or per 'char'. Default: 'word' */
  animateBy?: 'word' | 'char'
}

export function BlurText({
  text,
  className,
  delay = 0,
  animateBy = 'word',
}: BlurTextProps) {
  const segments = animateBy === 'word' ? text.split(' ') : text.split('')

  return (
    <motion.span
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: '-50px' }}
      className={className}
    >
      {segments.map((seg, i) => (
        <motion.span
          key={`${seg}-${i}`}
          variants={{
            hidden: { opacity: 0, filter: 'blur(12px)' },
            visible: {
              opacity: 1,
              filter: 'blur(0px)',
              transition: {
                duration: 0.5,
                delay: delay + i * 0.04,
                ease,
              },
            },
          }}
          className={`inline-block ${animateBy === 'word' ? 'mr-[0.3em]' : ''}`}
        >
          {seg === ' ' ? '\u00A0' : seg}
        </motion.span>
      ))}
    </motion.span>
  )
}
