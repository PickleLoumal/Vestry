import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import { DEMO_GOAL_CREATE_GROUP } from './mockData'
import { ScrollReveal } from './motion'
import { FeatureBlock, SectionTitle } from './primitives'

const noop = () => undefined

/**
 * Goals as a product capability — not a workflow walkthrough. The point is
 * that a goal in Vestry is quantified, guarded, and continuously scored from
 * the ledger, rather than a wish you note down once. One real goal card
 * carries the visual; three short columns name the properties.
 */

const GOAL_TRAITS = [
  {
    title: 'Quantified, not aspirational.',
    body: 'Every goal is a measurable target — months of runway, a savings rate, a balance — scored from your ledger, not a checkbox you tick by hand.',
  },
  {
    title: 'Guardrails, not just targets.',
    body: 'A goal can carry conditions that must hold while you chase it — so you don’t hit the headline number by quietly breaking something else.',
  },
  {
    title: 'Re-scored as your money moves.',
    body: 'Progress is recomputed from the books as your position changes — and Vestry tells you the moment a goal slips off track.',
  },
]

export function GoalsSection() {
  return (
    <section id="goals" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Goals, scored against your books."
          sub="Set a target Vestry can actually measure. It tracks progress from the ledger, holds the guardrails you set, and re-scores the goal every night as your money moves."
        />

        <div className="mt-12">
          <FeatureBlock
            title="A goal Vestry can measure."
            body="A primary metric to reach, a guardrail to hold, and a date to reach it by — scored from the ledger the moment it’s set, and every night after."
          >
            <ToolPermissionCard
              proposalGroup={DEMO_GOAL_CREATE_GROUP}
              messageId={5}
              canAct
              hideActions
              onApproveProposalGroup={noop}
              onRejectProposalGroup={noop}
              onEditProposalGroupItem={noop}
            />
          </FeatureBlock>
        </div>

        <div className="mt-12 grid grid-cols-1 md:grid-cols-3 gap-10 md:gap-12">
          {GOAL_TRAITS.map((trait, i) => (
            <ScrollReveal key={trait.title} delay={0.06 * i}>
              <div className="rule-top pt-6">
                <h3 className="text-[15px] font-medium tracking-tight text-zinc-900 mb-2">
                  {trait.title}
                </h3>
                <p className="text-[13px] text-zinc-600 leading-[1.65] tracking-[-0.005em]">
                  {trait.body}
                </p>
              </div>
            </ScrollReveal>
          ))}
        </div>
      </div>
    </section>
  )
}
