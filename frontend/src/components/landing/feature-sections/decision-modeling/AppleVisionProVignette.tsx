import appleVisionProCaseUrl from '@/assets/apple-vision-pro-case-new.png'
import { BudgetPaceTickStrip } from '@/components/budgeting/MonthlyPaceCard'

import { AppWindow, UserBubble } from '../../primitives'
import {
  APPLE_VISION_IMPACT_ROWS,
  APPLE_VISION_SOURCE_COUNT,
  APPLE_VISION_SOURCE_STACK,
  type AppleVisionImpactRow,
} from '../demo-data/affordability'
import { HkdAmount } from '../shared/HkdAmount'
import { RowInfoHover } from '../shared/RowInfoHover'
import { SourceIconStack } from '../shared/SourceIconStack'

function AppleVisionProCheckCard() {
  return (
    <div className="rounded-2xl bg-background p-3.5 ring-1 ring-foreground/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)]">
      <div className="flex items-center gap-4">
        <div className="flex size-[92px] shrink-0 items-center justify-center rounded-xl bg-surface-soft">
          <img
            src={appleVisionProCaseUrl}
            alt="Apple Vision Pro"
            className="size-[78px] object-contain"
            loading="lazy"
          />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-semibold leading-tight tracking-tight text-foreground">
            Apple Vision Pro
          </div>
          <div className="mt-0.5 text-[12px] tracking-tight text-subtle">Storage : 256GB</div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2 text-[15px] font-medium proportional-nums tracking-tight text-foreground">
            <HkdAmount amount="28,999" className="proportional-nums" />
            <span className="text-[11px] font-normal text-subtle">x2</span>
          </div>
        </div>
      </div>

      <div className="my-3 border-t border-border-soft" />

      <div className="flex items-center justify-end gap-3">
        <div className="text-right">
          <div className="text-[10px] tracking-tight text-subtle">Estimate Total</div>
          <div className="mt-0.5 text-[15px] font-medium proportional-nums tracking-tight text-foreground">
            <HkdAmount amount="57,998" className="proportional-nums" />
          </div>
        </div>
      </div>
    </div>
  )
}

function renderImpactNote(row: AppleVisionImpactRow) {
  if (!row.noteAmount) {
    return row.note
  }

  return (
    <>
      Immediate <HkdAmount amount={row.noteAmount} /> cash drain
    </>
  )
}

function AppleVisionProSourcesStack() {
  return <SourceIconStack domains={APPLE_VISION_SOURCE_STACK} count={APPLE_VISION_SOURCE_COUNT} />
}

export function AppleVisionProVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>
        I want to buy two Apple Vision Pros, one for me and one for my wife. Can we afford it?
      </UserBubble>
      <AppleVisionProCheckCard />
      <AppWindow>
        <div className="flex items-start justify-between gap-4 border-b border-border-soft pb-3">
          <div>
            <div className="text-[13px] font-medium tracking-tight text-foreground">Spend-shock</div>
          </div>
          <div className="text-right">
            <div className="text-[20px] font-medium tabular-nums tracking-tight text-foreground">
              <HkdAmount amount="57,998" />
            </div>
          </div>
        </div>

        <div className="mt-5">
          <div className="mb-2 flex items-baseline justify-between text-[11px] tracking-tight">
            <span className="font-medium text-muted-foreground">Liquid reserve after purchase</span>
            <span className="tabular-nums text-subtle">89.4% intact</span>
          </div>
          <div className="py-1">
            <BudgetPaceTickStrip ratio={0.894} />
          </div>
          <div className="mt-2 flex items-baseline justify-between text-[10px] tracking-tight">
            <span className="text-secondary-text tabular-nums">
              <HkdAmount amount="490,002" /> kept
            </span>
            <span className="text-subtle tabular-nums">
              <HkdAmount amount="57,998" /> spent
            </span>
          </div>
        </div>

        <dl className="mt-6 divide-y divide-border-soft border-t border-border-soft">
          {APPLE_VISION_IMPACT_ROWS.map((row) => (
            <div key={row.label} className="flex items-baseline justify-between py-3">
              <div className="min-w-0 flex-1 pr-2">
                <dt className="flex min-w-0 items-center gap-1.5 text-[12px] font-medium text-strong tracking-tight">
                  <span className="truncate">{row.label}</span>
                  <RowInfoHover note={renderImpactNote(row)} />
                </dt>
              </div>
              <div className="flex items-baseline gap-2 shrink-0">
                {row.before ? (
                  <>
                    <span className="text-[12px] text-subtle tabular-nums line-through">
                      {row.money ? <HkdAmount amount={row.before} /> : row.before}
                    </span>
                    <span className="text-[12px] text-subtle">→</span>
                  </>
                ) : null}
                <span className="text-[13px] font-semibold text-foreground tabular-nums">
                  {row.money ? <HkdAmount amount={row.after} /> : row.after}
                </span>
              </div>
            </div>
          ))}
        </dl>
      </AppWindow>
      <AppleVisionProSourcesStack />
    </div>
  )
}
