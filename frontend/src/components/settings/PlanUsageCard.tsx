import {
  BudgetCompositionStrip,
  formatBudgetCompositionShare,
} from '@/components/budgeting/BudgetCompositionStrip'
import { DailyPaceChart } from '@/components/charts/daily-pace-chart'
import { ArrowUpRight01Icon } from '@/components/common/sharpArrowIcons'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { Button } from '@/components/ui/Button'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Skeleton } from '@/components/ui/skeleton'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { Link } from 'react-router'
import { AiCostSummary, AiMoney } from './AiCost'
import { SettingsRow } from './SettingsPage'
import { DEMO_PLANS } from './demoPlans'
import {
  monthlyUsageDays,
  projectMonthlyUsage,
  shiftUsageMonth,
  usageDateLabel,
  usageMonthBounds,
} from './planUsagePresentation'
import type { usePlanUsage } from './usePlanUsage'
import './PlanUsageCard.css'

const MODEL_COLORS = [
  'var(--usage-blue)',
  'var(--usage-green)',
  'var(--usage-amber)',
  'var(--usage-violet)',
  'var(--usage-neutral)',
]
const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 })

function UsageAlertMarker() {
  return (
    <svg
      width="6"
      height="14"
      viewBox="0 0 6 14"
      className="shrink-0 text-amber-ink"
      aria-hidden="true"
    >
      <path d="M3 1V13" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  )
}

function DailyUsageTooltip({
  active,
  payload,
}: {
  active?: boolean
  payload?: readonly {
    payload?: {
      date: string
      tokens: number
      projectedTokens: number
      projected: boolean
      requests: number
    }
  }[]
}) {
  const day = payload?.[0]?.payload
  if (!active || !day) return null
  return (
    <div className="rounded-xl border border-border bg-background px-3 py-2 text-xs shadow-sm">
      <p className="font-medium">{usageDateLabel(day.date)}</p>
      <p className="mt-1 text-muted-foreground">
        {day.projected
          ? `${compact.format(day.projectedTokens)} projected tokens`
          : `${compact.format(day.tokens)} tokens · ${compact.format(day.requests)} requests`}
      </p>
    </div>
  )
}

export function PlanUsageCard({
  query,
  today,
  extraUsage,
  canEnableExtraUsage,
  onEnableExtraUsage,
}: {
  query: ReturnType<typeof usePlanUsage>
  today: string
  extraUsage: boolean
  canEnableExtraUsage: boolean
  onEnableExtraUsage: () => void
}) {
  const [plansOpen, setPlansOpen] = useState(false)
  const [highlightedModelKey, setHighlightedModelKey] = useState<string | null>(null)
  const data = query.data?.response
  const plan = { ...DEMO_PLANS[2], tokenLimit: data?.monthly_token_limit ?? 0 }
  const currentMonth = today.slice(0, 7)
  const month = query.data?.month ?? currentMonth
  const bounds = usageMonthBounds(month, today)
  const projection = data
    ? projectMonthlyUsage(data.daily, bounds.start, bounds.end, bounds.last, plan.tokenLimit)
    : null
  const days =
    data && projection
      ? monthlyUsageDays(data.daily, bounds.start, bounds.last).map((day) =>
          day.date > today
            ? {
                ...day,
                tokens: 0,
                projectedTokens: Math.round(projection.dailyAverage),
                projected: true,
              }
            : { ...day, projectedTokens: 0, projected: false }
        )
      : []
  const tokens = data?.totals.total_tokens ?? 0
  const models = data?.models ?? []
  const todayTokens = data?.daily.find((day) => day.date === today)?.total_tokens ?? 0
  const detailsHref = `${SETTINGS_PAGES.usage.href}?start_date=${bounds.start}&end_date=${bounds.end}`
  const resetDate = `${shiftUsageMonth(currentMonth, 1)}-01`
  const daysBeforeReset = projection?.limitDate
    ? Math.round(
        (Date.parse(`${resetDate}T00:00:00Z`) - Date.parse(`${projection.limitDate}T00:00:00Z`)) /
          86_400_000
      )
    : null
  const usageWarning =
    month === currentMonth && !extraUsage
      ? tokens >= plan.tokenLimit
        ? `You've used all your included tokens. Your allowance resets on ${usageDateLabel(resetDate)}.`
        : projection?.limitDate
          ? `At this pace, you'll run out around ${usageDateLabel(projection.limitDate)}, ${daysBeforeReset} ${daysBeforeReset === 1 ? 'day' : 'days'} before your tokens reset.`
          : null
      : null
  const daysUntilReset =
    Number(usageMonthBounds(currentMonth, today).last.slice(-2)) - Number(today.slice(-2)) + 1

  return (
    <>
      <div
        className={`${GROUPED_FORM_SURFACE_CLASS} plan-usage-card p-5`}
        aria-busy={query.isFetching}
      >
        {query.isPending ? (
          <output aria-label="Loading usage" className="block space-y-5">
            <Skeleton className="h-9 w-44" />
            <Skeleton className="h-2 w-full" />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-40 w-full" />
          </output>
        ) : query.isError ? (
          <div
            role="alert"
            className="flex items-center justify-between gap-4 text-sm text-muted-foreground"
          >
            Could not load usage.
            <Button type="button" variant="outline" size="sm" onClick={() => void query.refetch()}>
              Retry
            </Button>
          </div>
        ) : data ? (
          <>
            <div className="flex flex-wrap items-end justify-between gap-3">
              <p className="flex flex-wrap items-baseline gap-2">
                <span
                  className="vestry-type-display tabular-nums"
                  title={`${compact.format(tokens)} tokens`}
                >
                  {compact.format(tokens)}
                </span>
                <span
                  id={fields.tokenLimit.id}
                  tabIndex={-1}
                  className="settings-target vestry-type-small text-muted-foreground"
                >
                  of {compact.format(plan.tokenLimit)} included tokens
                </span>
              </p>
              <span className="vestry-type-small tabular-nums text-muted-foreground">
                {tokens <= plan.tokenLimit
                  ? `${compact.format(plan.tokenLimit - tokens)} left`
                  : `${compact.format(tokens - plan.tokenLimit)} over limit`}
                {month === currentMonth ? ` · resets in ${daysUntilReset} days` : ''}
              </span>
            </div>

            <div
              id={fields.modelUsage.id}
              tabIndex={-1}
              className="settings-target mt-5"
              aria-label={fields.modelUsage.text}
            >
              <div
                className="relative h-1.5 rounded-full bg-muted"
                aria-label={`${Math.round((tokens / plan.tokenLimit) * 100)} percent of monthly tokens used`}
              >
                <BudgetCompositionStrip
                  segments={models.map((model, index) => ({
                    key: `${model.provider}/${model.model_label}`,
                    label: model.model_label,
                    amount: model.total_tokens,
                    color: MODEL_COLORS[index % MODEL_COLORS.length],
                  }))}
                  bufferAmount={Math.max(plan.tokenLimit - tokens, 0)}
                  bufferLabel="Remaining tokens"
                  sortByAmount={false}
                  highlightedKey={highlightedModelKey}
                  onHighlightedKeyChange={setHighlightedModelKey}
                  ariaLabel="Token usage by model"
                  renderTooltip={(segment) => (
                    <span className="flex flex-col gap-1">
                      <span>{segment.label}</span>
                      <span className="tabular-nums text-muted-foreground">
                        {compact.format(segment.amount)} tokens ·{' '}
                        {formatBudgetCompositionShare(
                          segment.amount / (segment.key === 'buffer' ? plan.tokenLimit : tokens)
                        )}
                        {segment.key === 'buffer' ? ' of included tokens' : ' of usage'}
                      </span>
                    </span>
                  )}
                />
                <span
                  className="pointer-events-none absolute -top-1 -translate-x-1/2 bg-background"
                  style={{
                    left: `${((plan.tokenLimit * 0.8) / Math.max(plan.tokenLimit, tokens)) * 100}%`,
                  }}
                  aria-hidden
                >
                  <UsageAlertMarker />
                </span>
              </div>
              {models.length > 0 ? (
                <ul className="mt-4 grid gap-x-8 gap-y-2 sm:grid-cols-2">
                  {models.map((model, index) => (
                    <li
                      key={`${model.provider}/${model.model_label}`}
                      className={`-mx-2 flex min-w-0 items-center justify-between gap-3 rounded-md px-2 vestry-type-small transition-colors ${highlightedModelKey === `${model.provider}/${model.model_label}` ? 'bg-surface-soft' : ''}`}
                      onMouseEnter={() =>
                        setHighlightedModelKey(`${model.provider}/${model.model_label}`)
                      }
                      onMouseLeave={() => setHighlightedModelKey(null)}
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <span
                          className="size-1.5 shrink-0 rounded-full"
                          style={{ backgroundColor: MODEL_COLORS[index % MODEL_COLORS.length] }}
                          aria-hidden
                        />
                        <span className="truncate" title={model.model_label}>
                          {model.model_label}
                        </span>
                      </span>
                      <span className="flex shrink-0 gap-3 tabular-nums text-muted-foreground">
                        <span title={`${compact.format(model.total_tokens)} tokens`}>
                          {compact.format(model.total_tokens)}
                        </span>
                        <span className="min-w-8 text-right">
                          {tokens > 0 ? Math.round((model.total_tokens / tokens) * 100) : 0}%
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-4 vestry-type-small text-muted-foreground">No usage this month.</p>
              )}
              <div className="mt-3 flex flex-wrap gap-4 vestry-type-small text-muted-foreground">
                {projection && month === currentMonth && (
                  <span>Projected {compact.format(projection.projected)}</span>
                )}
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden="true" className="flex h-[1cap] w-1.5 shrink-0 justify-center">
                    <span className="h-full w-0.5 rounded-full bg-amber-ink" />
                  </span>
                  Alert at 80%
                </span>
              </div>
            </div>

            <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="flex min-w-0 flex-1 items-start gap-2.5 vestry-type-small text-muted-foreground">
                {usageWarning && (
                  <HugeiconsIcon
                    icon={Alert02Icon}
                    size={16}
                    strokeWidth={1.6}
                    className="mt-px shrink-0 text-amber-ink"
                    aria-hidden
                  />
                )}
                <span>
                  {usageWarning ?? `${compact.format(data.totals.requests)} requests this cycle`}
                </span>
              </p>
              <div className="flex shrink-0 items-center gap-2 self-end sm:self-auto">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!canEnableExtraUsage || extraUsage}
                  onClick={onEnableExtraUsage}
                >
                  {extraUsage ? 'On-demand usage enabled' : 'Enable on-demand usage'}
                </Button>
                <Button type="button" variant="ghost" size="sm" onClick={() => setPlansOpen(true)}>
                  See plans
                </Button>
              </div>
            </div>

            <section
              id={fields.dailyUsage.id}
              tabIndex={-1}
              className="settings-target mt-5 border-t border-foreground/[0.06] pt-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="vestry-type-title">{fields.dailyUsage.text}</h3>
                {month === currentMonth && (
                  <p className="vestry-type-small text-muted-foreground">
                    Today, {compact.format(todayTokens)} tokens so far
                  </p>
                )}
              </div>
              <div
                role="img"
                aria-label={`Daily token usage, ${usageDateLabel(bounds.start)} to ${usageDateLabel(bounds.end)}: ${compact.format(tokens)} tokens`}
                className="mt-4 h-36 w-full"
              >
                <DailyPaceChart
                  data={days}
                  actualKey="tokens"
                  projectedKey="projectedTokens"
                  today={today}
                  pace={plan.tokenLimit / Number(bounds.last.slice(-2))}
                  tooltip={<DailyUsageTooltip />}
                />
              </div>
              <div className="mt-2 flex flex-wrap justify-between gap-2 vestry-type-small text-muted-foreground">
                <span>{usageDateLabel(bounds.start)}</span>
                <span className="inline-flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="w-4 border-t border-dashed border-muted-foreground"
                  />
                  Even pace, {compact.format(plan.tokenLimit / Number(bounds.last.slice(-2)))} a day
                </span>
                <span>{usageDateLabel(bounds.last)}</span>
              </div>
            </section>

            <div
              id={fields.providerCost.id}
              tabIndex={-1}
              className="settings-target mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-foreground/[0.06] pt-4"
            >
              <div>
                <p className="vestry-type-small text-muted-foreground">
                  {fields.providerCost.text}
                </p>
                <p className="mt-1 vestry-type-title tabular-nums">
                  <AiCostSummary totals={data.totals} />
                </p>
              </div>
              <Button asChild variant="outline" size="sm">
                <Link to={detailsHref}>
                  <span className="inline-flex items-end gap-1">
                    View requests
                    <HugeiconsIcon
                      icon={ArrowUpRight01Icon}
                      size={14}
                      className="-translate-y-px"
                      aria-hidden
                    />
                  </span>
                </Link>
              </Button>
            </div>
          </>
        ) : null}
      </div>
      <Dialog open={plansOpen} onOpenChange={setPlansOpen}>
        <DialogContent showClose aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle className="text-sm font-medium leading-5">All plans</DialogTitle>
          </DialogHeader>
          <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
            {DEMO_PLANS.map((option) => (
              <SettingsRow key={option.id}>
                <div className="space-y-1">
                  <h3 className="vestry-type-title">{option.name}</h3>
                  <p className="vestry-type-small text-muted-foreground">
                    <AiMoney usd={option.monthlyPrice} /> a month ·{' '}
                    {compact.format(option.tokenLimit)} tokens
                  </p>
                </div>
                {plan.id === option.id && (
                  <Badge variant="muted" size="sm">
                    Current plan
                  </Badge>
                )}
              </SettingsRow>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}
