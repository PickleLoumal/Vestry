import { Activity03Icon, CalculateIcon, StrategyIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { StaggerReveal } from './motion'
import { SectionTitle } from './primitives'

type PrincipleVisual = 'motion' | 'decisions' | 'computed'

const principles = [
  {
    visual: 'motion' as const,
    title: 'Designed for constant change.',
    body: 'Your financial life is fluid, not static. Vestry models the real shape of your daily cash flows, card cycles, and long-term goals in real time, making sure your guidance is always grounded in what is happening right now.',
  },
  {
    visual: 'decisions' as const,
    title: 'Built around you.',
    body: "Generic financial rules don't fit unique realities. Vestry adapts to your specific goals, habits, and lifestyle, delivering personalized insights that actually make sense for your day-to-day.",
  },
  {
    visual: 'computed' as const,
    title: 'Calculations are absolute.',
    body: 'Vestry processes every balance, transaction, and projection through a strict mathematical ledger rather than letting an AI guess them. You get pure data for the numbers, and intelligent analysis for the context.',
  },
]

const principleIcons = {
  motion: Activity03Icon,
  decisions: StrategyIcon,
  computed: CalculateIcon,
} as const

function PrincipleGlyph({ visual }: { visual: PrincipleVisual }) {
  return (
    <div className="mb-7 flex h-[112px] w-full items-center text-zinc-900">
      <HugeiconsIcon icon={principleIcons[visual]} size={34} strokeWidth={1.55} aria-hidden />
    </div>
  )
}

export function PrinciplesSection() {
  return (
    <section className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="AI built for your money."
          sub="A financial answer is only useful if you can stake a decision on it. Vestry is designed around three rules that make that possible."
        />

        <StaggerReveal
          staggerDelay={0.08}
          className="mt-14 grid grid-cols-1 md:grid-cols-3 gap-10 md:gap-12"
        >
          {principles.map((p) => (
            <div key={p.title}>
              <PrincipleGlyph visual={p.visual} />
              <h3 className="text-[16px] font-medium tracking-tight text-zinc-900 mb-2.5">
                {p.title}
              </h3>
              <p className="text-left text-[14px] text-zinc-600 leading-[1.65] tracking-[-0.005em]">
                {p.body}
              </p>
            </div>
          ))}
        </StaggerReveal>
      </div>
    </section>
  )
}
