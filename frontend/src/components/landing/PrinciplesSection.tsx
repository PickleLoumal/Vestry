import { Activity03Icon, CalculateIcon, StrategyIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { StaggerReveal } from './motion'
import { SectionTitle } from './primitives'

type PrincipleVisual = 'motion' | 'decisions' | 'computed'

const principles = [
  {
    visual: 'motion' as const,
    title: 'Built for financial motion.',
    body: 'Your money does not sit still. Vestry tracks the changing shape of your cash flow, recurring bills, card cycles, goals, and commitments — so advice stays tied to the life you are actually living.',
  },
  {
    visual: 'decisions' as const,
    title: 'Built for decisions.',
    body: 'Ask before you spend, save, adjust a goal, or commit. Vestry turns the moving parts into scenarios, tradeoffs, and concrete next steps — so each answer helps you decide what to do now.',
  },
  {
    visual: 'computed' as const,
    title: 'Computed, not guessed.',
    body: 'Every balance, cash-flow read, and scenario comes from structured records or a quantitative engine — never from the language model. The AI supplies judgment, not invented numbers.',
  },
]

const principleIcons = {
  motion: Activity03Icon,
  decisions: StrategyIcon,
  computed: CalculateIcon,
} as const

function PrincipleGlyph({ visual }: { visual: PrincipleVisual }) {
  return (
    <div className="mb-7 flex h-[112px] w-full items-center">
      <div className="flex size-16 items-center justify-center rounded-2xl bg-zinc-50 text-zinc-900 ring-1 ring-zinc-200/70">
        <HugeiconsIcon icon={principleIcons[visual]} size={34} strokeWidth={1.55} aria-hidden />
      </div>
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
              <p className="text-justify text-[14px] text-zinc-600 leading-[1.65] tracking-[-0.005em] [text-align-last:left]">
                {p.body}
              </p>
            </div>
          ))}
        </StaggerReveal>
      </div>
    </section>
  )
}
