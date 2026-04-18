import { type MotionValue, motion, useScroll, useTransform } from 'framer-motion'
import { useRef } from 'react'

// Replaces the old Buffett quote. The previous manifesto was generic — usable on any
// wealth-management site. This one names a position that no competitor will copy:
// "You can't ask a chart a question. You can ask Vestry."
const MANIFESTO_LINE_1 = 'You cannot ask a chart'
const MANIFESTO_LINE_2 = 'a follow-up question.'
const ATTRIBUTION = '— the reason every personal-finance app eventually feels useless'

export function ManifestoSection() {
  const sectionRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({
    target: sectionRef as React.RefObject<HTMLElement>,
    offset: ['start start', 'end end'],
  })

  const words1 = MANIFESTO_LINE_1.split(' ')
  const words2 = MANIFESTO_LINE_2.split(' ')
  const total = words1.length + words2.length

  return (
    <section ref={sectionRef} className="relative bg-[#f5f4f0]" style={{ height: '220vh' }}>
      <div className="sticky top-0 h-screen flex items-center px-6 md:px-12">
        <div className="max-w-[1200px] mx-auto w-full">
          <div className="flex items-center gap-4 mb-12 text-[11px] tracking-tight text-zinc-400">
            <span>01</span>
            <div className="w-12 h-px bg-zinc-300/60" />
            <span>the missing layer</span>
          </div>

          <p className="text-3xl md:text-5xl lg:text-[3.5rem] font-sans tracking-tighter leading-[1.12] text-zinc-900">
            {words1.map((word, i) => {
              const start = i / total
              const end = start + 1.5 / total
              return (
                <StickyWord
                  key={`l1-${word}-${i}`}
                  word={word}
                  range={[start, Math.min(end, 1)]}
                  progress={scrollYProgress}
                />
              )
            })}
            <br />
            <span className="text-zinc-400">
              {words2.map((word, i) => {
                const idx = words1.length + i
                const start = idx / total
                const end = start + 1.5 / total
                return (
                  <StickyWord
                    key={`l2-${word}-${i}`}
                    word={word}
                    range={[start, Math.min(end, 1)]}
                    progress={scrollYProgress}
                    muted
                  />
                )
              })}
            </span>
          </p>

          <motion.div
            style={{ opacity: useTransform(scrollYProgress, [0.7, 0.88], [0, 1]) }}
            className="mt-14 max-w-[640px] space-y-5"
          >
            <p className="text-[15px] md:text-[17px] text-zinc-600 leading-[1.65] font-light tracking-tight">
              Monarch shows you a pie chart of last month. Origin hands you a single LLM and an
              upsell. Era pipes your data into a chatbot that has no memory of you. ChatGPT
              hallucinates the rate and forgets the question.
            </p>
            <p className="text-[15px] md:text-[17px] text-zinc-900 leading-[1.65] font-light tracking-tight">
              None of them can answer:{' '}
              <span className="italic">
                "If I commit to this purchase next quarter, do I still have runway through 2027 —
                assuming my equity vests on schedule and FX moves no more than ten percent against
                me?"
              </span>
            </p>
            <p className="text-[12px] text-zinc-400 tracking-tight pt-2">{ATTRIBUTION}</p>
          </motion.div>
        </div>
      </div>
    </section>
  )
}

function StickyWord({
  word,
  range,
  progress,
  muted = false,
}: {
  word: string
  range: [number, number]
  progress: MotionValue<number>
  muted?: boolean
}) {
  const opacity = useTransform(progress, range, [0.08, 1])
  return (
    <motion.span
      style={{ opacity }}
      className={`inline-block mr-[0.3em] will-change-[opacity] ${muted ? 'text-zinc-400' : 'text-zinc-800'}`}
    >
      {word}
    </motion.span>
  )
}
