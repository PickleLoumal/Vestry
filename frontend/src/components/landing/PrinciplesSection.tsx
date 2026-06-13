import { Calculator01Icon, EyeIcon, ValidationApprovalIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { StaggerReveal } from './motion'
import { SectionTitle } from './primitives'

const principles = [
  {
    icon: Calculator01Icon,
    title: 'Computed, not guessed.',
    body: 'Every number comes from your double-entry ledger or a quantitative engine — never from the language model. The AI reasons about your money; it cannot invent a balance.',
  },
  {
    icon: EyeIcon,
    title: 'Shows its working.',
    body: 'Each figure in an answer is underlined and cites the exact record it came from. Guardian re-derives every number against your ledger before you ever see it.',
  },
  {
    icon: ValidationApprovalIcon,
    title: 'Asks before it acts.',
    body: 'Vestry is read-only by default. Recording anything takes two approvals: you allow the action, then you review the exact entries before they post.',
  },
]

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
              <HugeiconsIcon
                icon={p.icon}
                size={28}
                strokeWidth={1.25}
                className="text-zinc-700 mb-5"
              />
              <h3 className="text-[16px] font-medium tracking-tight text-zinc-900 mb-2.5">
                {p.title}
              </h3>
              <p className="text-[14px] text-zinc-600 leading-[1.65] tracking-[-0.005em]">
                {p.body}
              </p>
            </div>
          ))}
        </StaggerReveal>
      </div>
    </section>
  )
}
