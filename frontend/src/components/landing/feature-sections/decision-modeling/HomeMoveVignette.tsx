import { cn } from '@/lib/utils'

import { AppWindow, UserBubble } from '../../primitives'
import { HOME_MOVE_STAT_ROWS } from '../demo-data/affordability'
import { HkdAmount } from '../shared/HkdAmount'
import { COMPOSITION_TRACK, TICK_FILL_DRAG } from '../shared/layout'

export function HomeMoveVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>Can I move to a larger flat with a new mortgage?</UserBubble>
      <AppWindow>
        <div className="flex items-start justify-between gap-4 border-b border-border-soft pb-4">
          <div>
            <div className="text-[13px] font-medium tracking-tight text-foreground">
              Monthly cash flow
            </div>
          </div>
        </div>

        <div className="mt-6 space-y-5">
          <div>
            <div className="mb-2 text-[11px] tracking-tight">
              <span className="text-subtle">Today</span>
            </div>
            <div className={cn(COMPOSITION_TRACK, 'h-2.5')}>
              <div className="h-full bg-surface-pressed" style={{ width: '42%' }} />
              <div className="h-full bg-zinc-500" style={{ width: '58%' }} />
            </div>
            <div className="mt-1.5 flex w-full text-[10px] tracking-tight text-subtle">
              <span className="truncate" style={{ width: '42%' }}>
                Living 42%
              </span>
              <span className="truncate text-secondary-text" style={{ width: '58%' }}>
                Surplus 58%
              </span>
            </div>
          </div>

          <div>
            <div className="mb-2 text-[11px] tracking-tight">
              <span className="font-medium text-foreground">After the move</span>
            </div>
            <div className={cn(COMPOSITION_TRACK, 'h-2.5')}>
              <div className="h-full bg-surface-pressed" style={{ width: '42%' }} />
              <div className="h-full" style={{ width: '27%', backgroundImage: TICK_FILL_DRAG }} />
              <div className="h-full bg-zinc-500" style={{ width: '31%' }} />
            </div>
            <div className="mt-1.5 flex w-full text-[10px] tracking-tight text-subtle">
              <span className="truncate" style={{ width: '42%' }}>
                Living 42%
              </span>
              <span className="truncate text-muted-foreground" style={{ width: '27%' }}>
                + Mortgage 27%
              </span>
              <span className="truncate text-secondary-text" style={{ width: '31%' }}>
                Surplus 31%
              </span>
            </div>
          </div>
        </div>

        <div className="mt-7 divide-y divide-border-soft border-t border-border-soft">
          {HOME_MOVE_STAT_ROWS.map((row) => (
            <div key={row.label} className="py-3">
              <div className="flex items-baseline justify-between">
                <div className="min-w-0 flex-1 pr-2">
                  <span className="block text-[12px] font-medium tracking-tight text-strong">
                    {row.label}
                  </span>
                  {row.note ? (
                    <span className="mt-0.5 block text-[11px] tracking-tight text-subtle">
                      {row.note}
                    </span>
                  ) : null}
                </div>
                <div className="flex shrink-0 items-baseline gap-2">
                  <span className="text-[12px] tabular-nums text-subtle line-through">
                    {row.money ? <HkdAmount amount={row.before} /> : row.before}
                  </span>
                  <span className="text-[12px] text-disabled" aria-hidden>
                    →
                  </span>
                  <span className="text-[13px] font-semibold tabular-nums tracking-tight text-foreground">
                    {row.money ? <HkdAmount amount={row.after} /> : row.after}
                  </span>
                </div>
              </div>
              {row.meta ? (
                <div className="mt-1.5 flex items-baseline justify-between gap-3 text-[11px] tracking-tight">
                  <span className="text-subtle">{row.meta.label}</span>
                  <span className="flex shrink-0 items-baseline gap-1.5 tabular-nums">
                    <span className="text-subtle line-through">{row.meta.before}</span>
                    <span className="text-disabled" aria-hidden>
                      →
                    </span>
                    <span className="font-semibold text-strong">{row.meta.after}</span>
                  </span>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      </AppWindow>
    </div>
  )
}
