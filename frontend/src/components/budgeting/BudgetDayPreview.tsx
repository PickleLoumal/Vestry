import { MoneyParts } from '@/components/common/MoneyParts'
import { AnchoredPreview } from '@/components/ui/AnchoredPreview'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { type CategoryForecast, budgetDayDate } from './categoryForecast'

export function shortBudgetDate(value: string) {
  return new Date(`${value}T00:00:00Z`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

/** Published future cumulative values are authoritative; differences are daily increments. */
export function budgetDayAmounts(forecast: CategoryForecast, day: number) {
  const projected = day > forecast.observed
  const index = day - forecast.observed - 1
  const cumulative = projected
    ? forecast.projectedSeries[index]
    : forecast.actual[day - 1]?.cumulative
  const previous =
    index === 0 ? forecast.actual.at(-1)?.cumulative : forecast.projectedSeries[index - 1]
  const daily = projected
    ? cumulative != null && previous != null
      ? cumulative - previous
      : null
    : forecast.actual[day - 1]?.amount
  return { projected, cumulative, daily }
}

/** Same preview lifecycle as ChatNavigationRail: cold delay, warm re-entry, stable anchor switching. */
export function useBudgetDayPreview() {
  const id = useId()
  const [preview, setPreview] = useState<{ day: number; anchor: HTMLElement } | null>(null)
  const [open, setOpen] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const warmUntil = useRef(0)
  const hover = useCallback(
    (day: number, anchor: HTMLElement) => {
      setPreview((current) =>
        current?.day === day && current.anchor === anchor ? current : { day, anchor }
      )
      if (!open && Date.now() < warmUntil.current) setOpen(true)
      else if (!open && timer.current === undefined)
        timer.current = setTimeout(() => {
          timer.current = undefined
          setOpen(true)
        }, 250)
    },
    [open]
  )
  const close = useCallback(() => {
    clearTimeout(timer.current)
    timer.current = undefined
    if (open) warmUntil.current = Date.now() + 300
    setOpen(false)
    setPreview(null)
  }, [open])
  const focus = (day: number, anchor: HTMLElement) => {
    clearTimeout(timer.current)
    timer.current = undefined
    setPreview({ day, anchor })
    setOpen(true)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  const hasPreview = preview != null
  useEffect(() => {
    if (!hasPreview) return
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    document.addEventListener('keydown', key)
    window.addEventListener('blur', close)
    return () => {
      document.removeEventListener('keydown', key)
      window.removeEventListener('blur', close)
    }
  }, [hasPreview, close])
  return { id, preview, open, hover, close, focus }
}

export function BudgetDayPreview({
  hover,
  plan,
  forecast,
}: {
  hover: ReturnType<typeof useBudgetDayPreview>
  plan: BudgetPlanResponse
  forecast: CategoryForecast
}) {
  if (!hover.open || !hover.preview) return null
  const { day, anchor } = hover.preview
  const { daily, cumulative, projected } = budgetDayAmounts(forecast, day)
  const money = (amount: number | null | undefined) =>
    amount == null ? (
      '—'
    ) : (
      <MoneyParts
        amount={amount}
        currency={plan.currency}
        options={currencyMoneyOptions(plan.currency)}
      />
    )
  return (
    <AnchoredPreview
      id={hover.id}
      anchor={anchor}
      placement="top"
      gap={8}
      className="budget-day-preview"
    >
      <div className="font-medium">{shortBudgetDate(budgetDayDate(plan, day))}</div>
      <div className="mt-1 grid grid-cols-[auto_auto] gap-x-4 text-muted-foreground">
        <span>{projected ? 'Projected daily' : 'Daily spend'}</span>
        <span className="text-right tabular-nums text-foreground">{money(daily)}</span>
        <span>{projected ? 'Projected cumulative' : 'Cumulative spend'}</span>
        <span className="text-right tabular-nums text-foreground">{money(cumulative)}</span>
      </div>
    </AnchoredPreview>
  )
}
