import {
  Activity03Icon,
  Book02Icon,
  CalculateIcon,
  LockIcon,
  StrategyIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { ScrollReveal, StaggerReveal } from './motion'

type PrincipleVisual = 'motion' | 'decisions' | 'computed' | 'academic' | 'harness'

const principles = [
  {
    visual: 'motion' as const,
    title: 'Finance is a dynamic process.',
    body: 'Your money is constantly in motion. Vestry models your daily cash flows and long-term goals in real time, keeping your financial plan aligned with what is actually happening right now.',
  },
  {
    visual: 'decisions' as const,
    title: 'A living financial profile.',
    body: 'Static rules cannot capture complex lives. Vestry continuously refines your financial profile based on your real decisions and habits, building a personalized context that grows more accurate over time.',
  },
  {
    visual: 'computed' as const,
    title: 'Deterministic at the core.',
    body: 'AI excels at reasoning but struggles with exact numbers. Vestry isolates deterministic calculations within a structured ledger, ensuring your financial analysis is always anchored in absolute mathematical truth.',
  },
  {
    visual: 'academic' as const,
    title: 'Academic-grade foundations.',
    body: 'No generic rules of thumb. Vestry integrates advanced financial economics and decision science into system-level rules, backing your planning with professional-grade rigor.',
  },
  {
    visual: 'harness' as const,
    title: 'Harness designed for finance.',
    body: 'AI requires boundaries to be trusted. Vestry wraps probabilistic reasoning in a deterministic control harness, keeping every insight bounded, auditable, and safe for serious decisions.',
  },
]

const principleIcons = {
  motion: Activity03Icon,
  decisions: StrategyIcon,
  computed: CalculateIcon,
  academic: Book02Icon,
  harness: LockIcon,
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
      <div className="max-w-[1700px] mx-auto">
        <ScrollReveal>
          <div className="scroll-mt-24 grid grid-cols-1 gap-8 md:grid-cols-[0.9fr_1.35fr] md:gap-14">
            <h2 className="text-[20px] font-semibold leading-[1.18] tracking-[-0.02em] text-zinc-900 text-balance md:text-[24px]">
              Financial Intelligence
            </h2>
            <p className="w-full text-[20px] font-semibold leading-[1.18] tracking-[-0.02em] text-zinc-900 md:text-[24px]">
              Empowering prudent wealth managers with academic-grade financial engineering. Vestry
              combines advanced reasoning with structured precision to back your serious decisions.
            </p>
          </div>
        </ScrollReveal>

        <StaggerReveal
          staggerDelay={0.08}
          className="mt-14 grid grid-cols-1 gap-10 sm:grid-cols-2 md:grid-cols-5 md:gap-12"
        >
          {principles.map((p) => (
            <div key={p.title}>
              <PrincipleGlyph visual={p.visual} />
              <h3 className="mb-1.5 min-h-[22px] text-[18px] font-semibold leading-[1.18] tracking-[-0.02em] text-zinc-900 md:min-h-[24px] md:text-[20px]">
                {p.title}
              </h3>
              <p className="text-left text-[18px] font-semibold leading-[1.18] tracking-[-0.02em] text-zinc-400 md:text-[20px]">
                {p.body}
              </p>
            </div>
          ))}
        </StaggerReveal>
      </div>
    </section>
  )
}
