import { Link } from 'react-router-dom'

import { DecisionModelingCarousel } from '../../DecisionModelingCarousel'
import { EDUCATION_FEASIBILITY, EDUCATION_HONEST } from '../../educationCapitalModel'
import { FeatureBlock, SectionTitle } from '../../primitives'
import { HkdAmount } from '../shared/HkdAmount'
import { hkdKAmount, hkdMAmount } from '../shared/money'
import { AffordabilityFactSpan } from './AffordabilityFactSpan'
import { AppleVisionProVignette } from './AppleVisionProVignette'
import { DecisionModelingChecklist } from './DecisionModelingChecklist'
import { EducationGoalVignette } from './EducationGoalVignette'
import { ScenarioVignette } from './ScenarioVignette'

function compactHkdM(value: number) {
  return <HkdAmount amount={hkdMAmount(value)} />
}

function compactHkdK(value: number) {
  return <HkdAmount amount={hkdKAmount(value)} />
}

function AffordabilityAnswerCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded-2xl bg-white px-4 py-3.5 text-[13px] leading-[1.75] tracking-tight text-zinc-700 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.055)] ring-1 ring-zinc-900/5">
      {children}
    </div>
  )
}

export function TripExampleSection() {
  return (
    <section id="trip" className="bg-white px-6 py-20 md:px-12 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle title="Guided by numbers, not your emotion." />
      </div>

      <DecisionModelingCarousel>
        <FeatureBlock
          title="Stress-test discretionary decisions against your capital momentum."
          body="Discretionary outlays are rarely isolated events. A major commitment, like a family vacation, is a direct pull on your portfolio's compounding momentum. Vestry maps these outlays against your actual capital call schedules and tax liabilities. Instead of guessing, you see the true opportunity cost on your net worth before making the commitment."
          bottomFooter={<DecisionModelingChecklist />}
        >
          <ScenarioVignette />
        </FeatureBlock>

        <FeatureBlock
          title="Model long-term plans as dated liabilities."
          body="A long-term plan is not a single savings number. Vestry turns multi-decade goals—from education ladders to retirement and family trusts—into dated cash flow schedules, checks what is funded today, prices the required annual top-up, and shows how much confidence each contribution level buys across the entire horizon."
          afterTitle={
            <Link
              to="/research"
              className="group inline-flex w-fit items-center gap-2 rounded-md border-b border-zinc-950/35 pb-0.5 text-[13px] font-medium tracking-tight text-zinc-950 transition-colors hover:border-zinc-950 focus:outline-none focus-visible:ring-2 focus-visible:ring-zinc-950/20"
            >
              See how we came up with this result
              <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
                →
              </span>
            </Link>
          }
          textFooter={
            <AffordabilityAnswerCard>
              This long-term plan is workable, but not automatic. The family has{' '}
              {compactHkdM(EDUCATION_HONEST.earmarked)} set aside against a{' '}
              {compactHkdM(EDUCATION_HONEST.realPresentValue)} present-value liability ladder. The
              required yearly top-up is about {compactHkdK(EDUCATION_FEASIBILITY.requiredLevel)},
              while affordable capacity is about {compactHkdK(EDUCATION_FEASIBILITY.affordable)}.
              That is why φ ≈ 1.30 means roughly 30% room above the line.
            </AffordabilityAnswerCard>
          }
          delay={0.03}
        >
          <EducationGoalVignette />
        </FeatureBlock>

        <FeatureBlock
          title="One-time purchases face a spend-shock test."
          body="A major one-time purchase is not judged like groceries. Vestry tests post-spend emergency coverage, net-burn runway, recovery months, and concentration ratio before calling it affordable, to protect your long-term wealth trajectory."
          textFooter={
            <AffordabilityAnswerCard>
              Yes, you can afford it, but only as a contained one-time shock. After the purchase,
              liquid reserves still show <AffordabilityFactSpan name="appleReserveIntact" /> intact
              and emergency coverage remains at{' '}
              <AffordabilityFactSpan name="appleEmergencyCoverage" />. The main tradeoff is
              recovery: the purchase is <AffordabilityFactSpan name="appleConcentrationRatio" /> of
              current net worth and takes <AffordabilityFactSpan name="appleRecoveryTime" /> to
              rebuild. Buy them only if the next two months do not already need that cash.
            </AffordabilityAnswerCard>
          }
          reverse
          delay={0.04}
        >
          <AppleVisionProVignette />
        </FeatureBlock>
      </DecisionModelingCarousel>
    </section>
  )
}
