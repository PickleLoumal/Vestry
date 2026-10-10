import {
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDown01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'

import { AppWindow, UserBubble } from '../../primitives'
import {
  TRAVEL_RECOMMENDATION,
  TRAVEL_SCENARIOS,
  TRAVEL_SCENARIO_PROMPT,
} from '../demo-data/travel'
import { HkdAmount } from '../shared/HkdAmount'
import { TravelResearchFooter, TravelSourcesStack } from './TravelResearchCards'

function ScenarioMetricDelta({
  before,
  after,
}: {
  before: string
  after: string
}) {
  return (
    <div className="flex items-baseline gap-1.5 shrink-0">
      <span className="text-[11px] text-subtle tabular-nums line-through">{before}</span>
      <span className="text-[11px] text-disabled">→</span>
      <span className="text-[12px] font-semibold tabular-nums text-foreground">{after}</span>
    </div>
  )
}

export function ScenarioVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>{TRAVEL_SCENARIO_PROMPT}</UserBubble>
      <TravelResearchFooter />
      <AppWindow>
        <div className="pb-3">
          <div className="text-[13px] font-semibold tracking-tight text-foreground">
            {TRAVEL_RECOMMENDATION.title}
          </div>
          <p className="mt-1.5 text-[11px] leading-[1.6] text-muted-foreground tracking-tight">
            {TRAVEL_RECOMMENDATION.body}
          </p>
        </div>
        <div
          className="relative mt-2"
          style={{
            WebkitMaskImage:
              'linear-gradient(to bottom, transparent, white 55px, white calc(100% - 55px), transparent)',
            maskImage:
              'linear-gradient(to bottom, transparent, white 55px, white calc(100% - 55px), transparent)',
          }}
        >
          <div className="divide-y divide-border-soft">
            {TRAVEL_SCENARIOS.map((scenario) => (
              <div
                key={scenario.name}
                className={`py-3 flex items-baseline gap-2.5 ${scenario.pick ? '' : 'opacity-80'}`}
              >
                <span className="inline-flex w-4 shrink-0 justify-center">
                  {scenario.pick ? (
                    <span className="inline-flex size-3.5 items-center justify-center rounded-full bg-emerald-600 text-white">
                      <HugeiconsIcon icon={Tick02Icon} size={8} strokeWidth={3} aria-hidden />
                    </span>
                  ) : null}
                </span>
                <span className="w-[52px] shrink-0 text-[13px] font-medium tracking-tight text-foreground">
                  {scenario.name}
                </span>
                <span className="w-[92px] shrink-0 text-[14px] text-foreground tabular-nums tracking-tight">
                  <HkdAmount amount={scenario.total} />
                </span>
                <div className="ml-auto flex items-center gap-4 shrink-0">
                  <ScenarioMetricDelta
                    before={scenario.runway.before}
                    after={scenario.runway.after}
                  />
                  <div className="flex items-center gap-1 shrink-0 text-foreground">
                    <HugeiconsIcon
                      icon={ArrowDown01Icon}
                      size={12}
                      strokeWidth={2}
                      className="text-subtle"
                      aria-hidden
                    />
                    <span className="text-[12px] font-semibold tabular-nums">{scenario.drag}</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </AppWindow>
      <TravelSourcesStack />
    </div>
  )
}
