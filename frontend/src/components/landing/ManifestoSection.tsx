import { useRef } from 'react'
import { motion, useScroll, useTransform, type MotionValue } from 'framer-motion'

const MANIFESTO =
  'Risk comes from not knowing what you\'re doing.'
const ATTRIBUTION = '— Warren Buffett'

/**
 * Scroll-pinned manifesto: the section is tall (200vh) so the user
 * must scroll through the entire text reveal before moving on.
 * The inner content stays sticky in the center of the viewport.
 */
export function ManifestoSection() {
  const sectionRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({
    target: sectionRef as React.RefObject<HTMLElement>,
    offset: ['start start', 'end end'],
  })

  const words = MANIFESTO.split(' ')

  return (
    <section
      ref={sectionRef}
      className="relative bg-[#f5f4f0]"
      style={{ height: '200vh' }}
    >
      {/* Sticky container — stays centered while user scrolls through */}
      <div className="sticky top-0 h-screen flex items-center px-6 md:px-12">
        <div className="max-w-[1200px] mx-auto w-full">
          <p className="text-3xl md:text-5xl lg:text-[3.5rem] font-sans tracking-tighter leading-[1.15]">
            {words.map((word, i) => {
              const start = i / words.length
              const end = start + 1.5 / words.length
              return (
                <StickyWord
                  key={`${word}-${i}`}
                  word={word}
                  range={[start, Math.min(end, 1)]}
                  progress={scrollYProgress}
                />
              )
            })}
          </p>

          {/* Attribution — fades in when text is fully revealed */}
          <motion.p
            style={{ opacity: useTransform(scrollYProgress, [0.75, 0.9], [0, 1]) }}
            className="mt-12 text-lg md:text-xl text-zinc-400 tracking-tight"
          >
            {ATTRIBUTION}
          </motion.p>
        </div>
      </div>
    </section>
  )
}

function StickyWord({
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
      className="inline-block mr-[0.3em] will-change-[opacity] text-zinc-800"
    >
      {word}
    </motion.span>
  )
}
