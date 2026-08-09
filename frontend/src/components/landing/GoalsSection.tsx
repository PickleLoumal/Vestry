import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import { DEMO_GOAL_CREATE_GROUP } from './mockData'
import { ScrollReveal } from './motion'
import { FeatureBlock, SectionTitle } from './primitives'

const noop = () => undefined

/** Goals as one composable, ledger-backed domain contract. */

const GOAL_TRAITS = [
  {
    title: 'Factors with defined boundaries.',
    body: 'Enable the factors that define success, then set a healthy and critical boundary for each one.',
  },
  {
    title: 'The right window for each factor.',
    body: 'Measure a current position, a calendar month, or a trailing period without collapsing different windows into one metric.',
  },
  {
    title: 'Funding when the Goal needs it.',
    body: 'Add a currency and funding target when capital must accumulate; factor health and funding progress remain distinct.',
  },
]

export function GoalsSection() {
  return (
    <section id="goals" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Goals, measured from your books."
          sub="Combine ledger-backed factors with explicit healthy and critical boundaries, choose the window each factor measures, and add a funding plan when the Goal needs dedicated capital."
        />

        <div className="mt-12">
          <FeatureBlock
            title="One Goal, one clear definition."
            body="This Goal combines an enabled liquidity factor, its measurement window and boundaries, with an optional funding plan—each sourced from the ledger."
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
