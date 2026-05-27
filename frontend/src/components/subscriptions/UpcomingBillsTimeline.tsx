import { Card, CardContent } from '@/components/ui/Card'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { useMemo } from 'react'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { type UpcomingBill, collectUpcomingBills, formatMoney, getCurrencySymbol } from './utils'

interface UpcomingBillsTimelineProps {
  subscriptions: SubscriptionResponse[]
  windowDays?: number
  baseCurrency?: string
}

interface DayCell {
  index: number
  date: Date
  isWeekStart: boolean
  isMonthStart: boolean
  bills: UpcomingBill[]
}

function buildDayCells(bills: UpcomingBill[], windowDays: number): DayCell[] {
  const today = new Date()
  today.setHours(0, 0, 0, 0)

  const cells: DayCell[] = []
  for (let i = 0; i <= windowDays; i += 1) {
    const date = new Date(today)
    date.setDate(today.getDate() + i)
    cells.push({
      index: i,
      date,
      isWeekStart: date.getDay() === 1,
      isMonthStart: date.getDate() === 1,
      bills: bills.filter((bill) => bill.daysFromToday === i),
    })
  }
  return cells
}

function formatTooltipDate(date: Date): string {
  return new Intl.DateTimeFormat('en-HK', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  }).format(date)
}

export function UpcomingBillsTimeline({
  subscriptions,
  windowDays = 30,
  baseCurrency = 'HKD',
}: UpcomingBillsTimelineProps) {
  const bills = useMemo(
    () => collectUpcomingBills(subscriptions, windowDays),
    [subscriptions, windowDays]
  )

  const cells = useMemo(() => buildDayCells(bills, windowDays), [bills, windowDays])

  const totalAhead = useMemo(
    () => bills.reduce((sum, bill) => sum + bill.subscription.amount, 0),
    [bills]
  )

  /** First-of-month markers for the strip above the track. */
  const monthMarkers = useMemo(() => {
    const seen = new Map<string, { date: Date; index: number }>()
    cells.forEach((cell) => {
      const key = `${cell.date.getFullYear()}-${cell.date.getMonth()}`
      if (!seen.has(key)) {
        seen.set(key, { date: cell.date, index: cell.index })
      }
    })
    return Array.from(seen.values())
  }, [cells])

  return (
    <Card
      className="rounded-[18px] border border-zinc-200/20 bg-[#F7F7F7] px-1.5 pb-1.5 pt-0 text-left shadow-[0_1px_2px_rgba(0,0,0,0.02),0_4px_12px_rgba(0,0,0,0.025)]"
      aria-label={`Upcoming bills in the next ${windowDays} days`}
    >
      <div className="flex min-w-0 flex-col">
        <div className="flex h-[29px] w-full items-center justify-between gap-3 px-1">
          <span className="text-xs font-normal text-muted-foreground">
            Forward calendar · next {windowDays} days
          </span>
          <div className="flex items-center gap-3 text-[11px] text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-foreground" aria-hidden />
              Bill
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-rose-500" aria-hidden />≤ 3d
            </span>
          </div>
        </div>

        <Card className="min-w-0 overflow-visible rounded-xl border border-zinc-200/25 bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.05)] ring-1 ring-black/[0.02]">
          <CardContent className="flex flex-col gap-5 px-5 py-5 lg:px-6">
            {/* Summary line */}
            <p className="text-sm text-muted-foreground">
              {bills.length === 0 ? (
                'No charges projected in this window.'
              ) : (
                <>
                  <span className="text-foreground">
                    {bills.length} {bills.length === 1 ? 'charge' : 'charges'}
                  </span>{' '}
                  totalling{' '}
                  <span className="tabular-nums text-foreground">
                    {formatMoney(totalAhead, baseCurrency)}
                  </span>{' '}
                  <span className="text-muted-foreground/70">(face value, mixed currencies)</span>
                </>
              )}
            </p>

            <div className="relative">
              {/* Month strip */}
              <div className="relative mb-2 h-4">
                {monthMarkers.map((marker) => {
                  const monthLabel = new Intl.DateTimeFormat('en-HK', { month: 'short' }).format(
                    marker.date
                  )
                  const leftPct = (marker.index / windowDays) * 100
                  return (
                    <span
                      key={marker.index}
                      className="absolute text-[10px] font-medium uppercase tracking-[0.16em] text-muted-foreground/70"
                      style={{
                        left: `${leftPct}%`,
                        transform: marker.index === 0 ? 'none' : 'translateX(-50%)',
                      }}
                    >
                      {monthLabel}
                    </span>
                  )
                })}
              </div>

              {/* Hairline track + day cells */}
              <div className="relative h-16 overflow-visible">
                <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-zinc-200/70" />

                <div
                  className="relative grid h-full"
                  style={{ gridTemplateColumns: `repeat(${cells.length}, minmax(0, 1fr))` }}
                >
                  {cells.map((cell) => {
                    const hasBills = cell.bills.length > 0
                    const totalForDay = cell.bills.reduce(
                      (sum, bill) => sum + bill.subscription.amount,
                      0
                    )
                    const isImminent = cell.index <= 3
                    const isToday = cell.index === 0

                    return (
                      <div
                        key={cell.index}
                        className="group relative flex h-full flex-col items-center justify-center"
                      >
                        <button
                          type="button"
                          tabIndex={hasBills ? 0 : -1}
                          aria-label={
                            hasBills
                              ? `${formatTooltipDate(cell.date)}: ${cell.bills.length} ${cell.bills.length === 1 ? 'bill' : 'bills'} totalling ${formatMoney(totalForDay, baseCurrency)}`
                              : `${formatTooltipDate(cell.date)}: no bills`
                          }
                          className={cn(
                            'absolute inset-0 flex flex-col items-center justify-center focus:outline-none',
                            'focus-visible:rounded-md focus-visible:ring-2 focus-visible:ring-ring',
                            hasBills ? 'cursor-pointer' : 'cursor-default'
                          )}
                        >
                          <span
                            className={cn(
                              'absolute top-1/2 h-2 w-px -translate-y-1/2 bg-zinc-200',
                              cell.isMonthStart && 'h-3 bg-zinc-300',
                              cell.isWeekStart && !cell.isMonthStart && 'h-2.5 bg-zinc-200'
                            )}
                          />

                          {isToday && (
                            <span
                              className="absolute top-1.5 h-2 w-px bg-foreground"
                              aria-hidden="true"
                            />
                          )}

                          {hasBills && (
                            <>
                              <span
                                className={cn(
                                  'absolute top-1/2 z-10 h-2 w-2 -translate-y-1/2 rounded-full ring-2 ring-white transition-transform duration-200',
                                  isImminent ? 'bg-rose-500' : 'bg-foreground',
                                  'group-hover:scale-150 group-focus-within:scale-150'
                                )}
                              />
                              {cell.bills.length > 1 && (
                                <span
                                  className={cn(
                                    'absolute bottom-0 z-10 text-[9px] font-medium tabular-nums leading-none',
                                    isImminent ? 'text-rose-600' : 'text-muted-foreground'
                                  )}
                                >
                                  {cell.bills.length}
                                </span>
                              )}
                            </>
                          )}
                        </button>

                        {/* Hover/focus popover */}
                        {hasBills && (
                          <div
                            role="tooltip"
                            className={cn(
                              'pointer-events-none absolute bottom-full left-1/2 z-30 mb-3 w-64 -translate-x-1/2',
                              'origin-bottom scale-95 rounded-xl border border-zinc-200/70 bg-white p-3 opacity-0 shadow-xl shadow-zinc-900/5',
                              'transition-all duration-200',
                              'group-hover:scale-100 group-hover:opacity-100',
                              'group-focus-within:scale-100 group-focus-within:opacity-100'
                            )}
                          >
                            <p className="mb-2 text-[11px] text-muted-foreground">
                              {formatTooltipDate(cell.date)}
                              {isToday && ' · today'}
                            </p>
                            <ul className="flex flex-col gap-1.5">
                              {cell.bills.map((bill) => (
                                <li
                                  key={bill.subscription.id}
                                  className="flex items-center justify-between gap-2 text-xs"
                                >
                                  <span className="flex min-w-0 items-center gap-2">
                                    <SubscriptionBrandMark
                                      name={bill.subscription.name}
                                      sourceUrl={bill.subscription.source_url}
                                      iconKey={bill.subscription.icon_key}
                                      iconUrl={bill.subscription.icon_url}
                                      size="sm"
                                    />
                                    <span className="truncate font-medium text-foreground">
                                      {bill.subscription.name}
                                    </span>
                                  </span>
                                  <span className="shrink-0 tabular-nums text-foreground">
                                    {getCurrencySymbol(bill.subscription.currency)}
                                    {bill.subscription.amount.toLocaleString()}
                                  </span>
                                </li>
                              ))}
                            </ul>
                            {cell.bills.length > 1 && (
                              <div className="mt-2 border-t border-zinc-200/70 pt-2 text-[11px] text-muted-foreground">
                                Total ·{' '}
                                <span className="tabular-nums text-foreground">
                                  {formatMoney(totalForDay, baseCurrency)}
                                </span>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>

              {/* Day-index labels */}
              <div
                className="mt-2 grid h-3 text-[10px] text-muted-foreground/70"
                style={{ gridTemplateColumns: `repeat(${cells.length}, minmax(0, 1fr))` }}
              >
                {cells.map((cell) => (
                  <span key={cell.index} className="flex justify-center">
                    {cell.index === 0
                      ? 'Today'
                      : cell.index === windowDays
                        ? `+${windowDays}d`
                        : cell.isWeekStart
                          ? new Intl.DateTimeFormat('en-HK', { day: 'numeric' }).format(cell.date)
                          : ''}
                  </span>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </Card>
  )
}
