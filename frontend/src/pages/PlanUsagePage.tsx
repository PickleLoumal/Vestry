import {
  BudgetCompositionStrip,
  formatBudgetCompositionShare,
} from '@/components/budgeting/BudgetCompositionStrip'
import {
  ArrowLeft01Icon,
  ArrowRight01Icon,
  ArrowUpRight01Icon,
} from '@/components/common/sharpArrowIcons'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { AiCostSummary, AiCurrencyProvider, AiMoney } from '@/components/settings/AiCost'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { DEMO_PLANS } from '@/components/settings/demoPlans'
import {
  monthlyUsageDays,
  projectMonthlyUsage,
  shiftUsageMonth,
  usageDateLabel,
  usageMonthBounds,
} from '@/components/settings/planUsagePresentation'
import { useAiReportingCurrency } from '@/components/settings/useAiReportingCurrency'
import { usePlanUsage } from '@/components/settings/usePlanUsage'
import {
  type PlanUsagePreferences,
  usePlanUsagePreferences,
} from '@/components/settings/usePlanUsagePreferences'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Badge } from '@/components/ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { Alert02Icon, Calendar03Icon, PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { Link } from 'react-router'
import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip } from 'recharts'
import { toast } from 'sonner'
import './PlanUsagePage.css'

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

export function PlanUsagePage() {
  const { me } = useUserAuth()
  const { preferences, updatePreferences } = usePlanUsagePreferences(me?.id)
  const { extraUsage, spendLimit } = preferences
  const savePreferences = (patch: Partial<PlanUsagePreferences>) => {
    if (!me?.id) return false
    try {
      updatePreferences(patch)
      return true
    } catch {
      toast.error('Could not save plan preferences', {
        description: 'Allow local storage and try again.',
      })
      return false
    }
  }
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const [selectedMonth, setSelectedMonth] = useState<string | null>(null)
  const plan = DEMO_PLANS[2]
  const [plansOpen, setPlansOpen] = useState(false)
  const [usageInfoOpen, setUsageInfoOpen] = useState(false)
  const conversion = useAiReportingCurrency()
  const { currency: reportingCurrency, rate: reportingRate } = conversion
  const [spendLimitOpen, setSpendLimitOpen] = useState(false)
  const [spendLimitDraft, setSpendLimitDraft] = useState('')
  const [highlightedModelKey, setHighlightedModelKey] = useState<string | null>(null)
  const currentMonth = today.slice(0, 7)
  const requestedMonth = selectedMonth ?? currentMonth
  const query = usePlanUsage(requestedMonth, today, timezone)
  const data = query.data?.response
  const month = query.data?.month ?? requestedMonth
  const bounds = usageMonthBounds(month, today)
  const months = [...new Set([currentMonth, ...(data?.available_months ?? [])])]
    .filter((value) => value <= currentMonth)
    .sort()
  const previousMonth = months.filter((value) => value < month).at(-1) ?? null
  const nextMonth = months.find((value) => value > month) ?? null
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
  const cycleResetDate = `${shiftUsageMonth(month, 1)}-01`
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
    <AiCurrencyProvider value={conversion}>
      <SettingsPage
        title={
          <>
            {SETTINGS_PAGES.plan.text}
            <sup className="top-[calc(-0.5em_-_2px)] ml-2 text-[10px] font-medium tracking-wide text-muted-foreground">
              BETA
            </sup>
          </>
        }
      >
        <section className="space-y-3">
          <SettingsSectionTitle>{fields.plan.text}</SettingsSectionTitle>
          <div className={GROUPED_FORM_SURFACE_CLASS}>
            <SettingsRow id={fields.plan.id}>
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <h3 className="vestry-type-title">{plan.name}</h3>
                  <Badge size="sm" className="bg-green-soft text-green-ink">
                    Active
                  </Badge>
                </div>
                <p className="vestry-type-small text-muted-foreground">
                  Renews on {usageDateLabel(resetDate)}. Next charge{' '}
                  <AiMoney usd={plan.monthlyPrice} />.
                </p>
              </div>
              <div className="flex items-center gap-4">
                <p className="flex items-baseline gap-1.5">
                  <AiMoney className="vestry-type-display" usd={plan.monthlyPrice} />
                  <span className="vestry-type-small text-muted-foreground">a month</span>
                </p>
              </div>
            </SettingsRow>
          </div>
        </section>

        <section id={fields.monthlyUsage.id} tabIndex={-1} className="settings-target space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 pr-4">
            <SettingsSectionTitle>{fields.monthlyUsage.text}</SettingsSectionTitle>
            <fieldset aria-label="Usage month" className="m-0 flex items-center gap-2 border-0 p-0">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Back to current month"
                title="Back to current month"
                disabled={month === currentMonth || query.isPlaceholderData}
                onClick={() => setSelectedMonth(null)}
              >
                <HugeiconsIcon icon={Calendar03Icon} size={14} aria-hidden />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Previous month"
                disabled={!previousMonth || query.isPlaceholderData}
                onClick={() => setSelectedMonth(previousMonth)}
              >
                <HugeiconsIcon icon={ArrowLeft01Icon} size={14} aria-hidden />
              </Button>
              <span className="vestry-type-small min-w-28 text-center tabular-nums">
                {usageDateLabel(month, true)}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Next month"
                disabled={!nextMonth || query.isPlaceholderData}
                onClick={() => {
                  setSelectedMonth(nextMonth === currentMonth ? null : nextMonth)
                }}
              >
                <HugeiconsIcon icon={ArrowRight01Icon} size={14} aria-hidden />
              </Button>
            </fieldset>
          </div>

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
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void query.refetch()}
                >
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
                    <p className="mt-4 vestry-type-small text-muted-foreground">
                      No usage this month.
                    </p>
                  )}
                  <div className="mt-3 flex flex-wrap gap-4 vestry-type-small text-muted-foreground">
                    {projection && month === currentMonth && (
                      <span>Projected {compact.format(projection.projected)}</span>
                    )}
                    <span className="inline-flex items-center gap-1.5">
                      <span
                        aria-hidden="true"
                        className="flex h-[1cap] w-1.5 shrink-0 justify-center"
                      >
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
                      {usageWarning ??
                        `${compact.format(data.totals.requests)} requests this cycle`}
                    </span>
                  </p>
                  <div className="flex shrink-0 items-center gap-2 self-end sm:self-auto">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={!me?.id || extraUsage}
                      onClick={() => savePreferences({ extraUsage: true })}
                    >
                      {extraUsage ? 'On-demand usage enabled' : 'Enable on-demand usage'}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => setPlansOpen(true)}
                    >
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
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={days}
                        accessibilityLayer
                        margin={{ top: 8, right: 0, bottom: 0, left: 0 }}
                        barCategoryGap="16%"
                      >
                        <Tooltip
                          content={<DailyUsageTooltip />}
                          cursor={{ fill: 'var(--muted)', opacity: 0.5 }}
                        />
                        <Bar
                          dataKey="tokens"
                          stackId="usage"
                          radius={[3, 3, 0, 0]}
                          isAnimationActive={false}
                        >
                          {days.map((day) => (
                            <Cell
                              key={day.date}
                              fill={
                                day.date === today ? 'var(--foreground)' : 'var(--muted-foreground)'
                              }
                              fillOpacity={day.date === today ? 1 : 0.35}
                            />
                          ))}
                        </Bar>
                        <Bar
                          dataKey="projectedTokens"
                          stackId="usage"
                          radius={[3, 3, 0, 0]}
                          isAnimationActive={false}
                          fill="var(--muted-foreground)"
                          fillOpacity={0.12}
                        />
                        <ReferenceLine
                          y={plan.tokenLimit / Number(bounds.last.slice(-2))}
                          stroke="var(--muted-foreground)"
                          strokeDasharray="3 3"
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <div className="mt-2 flex flex-wrap justify-between gap-2 vestry-type-small text-muted-foreground">
                    <span>{usageDateLabel(bounds.start)}</span>
                    <span className="inline-flex items-center gap-2">
                      <span
                        aria-hidden="true"
                        className="w-4 border-t border-dashed border-muted-foreground"
                      />
                      Even pace, {compact.format(plan.tokenLimit / Number(bounds.last.slice(-2)))} a
                      day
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
          <p className="vestry-type-small text-muted-foreground">
            {usageDateLabel(bounds.start)} – {usageDateLabel(cycleResetDate)}.
            {month === currentMonth && projection && (
              <>
                {' '}
                {projection.windowDays === 7
                  ? 'Projections use your last 7 days.'
                  : `Projections use this cycle’s ${projection.windowDays} ${projection.windowDays === 1 ? 'day' : 'days'} so far.`}
              </>
            )}
          </p>
        </section>
        <section className="space-y-3">
          <SettingsSectionTitle>{fields.extraUsage.text}</SettingsSectionTitle>
          <div className={`${GROUPED_FORM_SURFACE_CLASS} px-4`}>
            <SettingsRow id={fields.extraUsage.id} className="px-0">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <label htmlFor="plan-extra-usage" className="vestry-type-title">
                    {fields.extraUsage.text}
                  </label>
                  <Badge variant="muted" size="sm" className="rounded-md">
                    Recommended
                  </Badge>
                </div>
                <p
                  id="on-demand-usage-description"
                  className="vestry-type-small text-muted-foreground"
                >
                  Continue beyond your plan’s included usage limits.{' '}
                  <button
                    type="button"
                    className="underline underline-offset-2 hover:text-foreground"
                    onClick={() => setUsageInfoOpen(true)}
                  >
                    Learn more
                  </button>
                </p>
              </div>
              <Switch
                id="plan-extra-usage"
                checked={extraUsage}
                disabled={!me?.id}
                onCheckedChange={(extraUsage) => savePreferences({ extraUsage })}
                aria-describedby="on-demand-usage-description"
              />
            </SettingsRow>
            <SettingsRow id={fields.spendLimit.id} className="border-t border-border-soft px-0">
              <div className="space-y-1">
                <h3 className="vestry-type-title">{fields.spendLimit.text}</h3>
                <p className="vestry-type-small text-muted-foreground">
                  A monthly spend limit for on-demand usage.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span className="vestry-type-normal tabular-nums">
                  {spendLimit === null ? 'No Limit' : <AiMoney usd={spendLimit} />}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Edit spend limit"
                  disabled={!me?.id}
                  onClick={() => {
                    setSpendLimitDraft(
                      spendLimit === null || reportingRate === null
                        ? ''
                        : (spendLimit * reportingRate).toFixed(2)
                    )
                    setSpendLimitOpen(true)
                  }}
                >
                  <HugeiconsIcon icon={PencilEdit02Icon} size={16} aria-hidden />
                </Button>
              </div>
            </SettingsRow>
          </div>
        </section>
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
        <Dialog open={usageInfoOpen} onOpenChange={setUsageInfoOpen}>
          <DialogContent showClose>
            <DialogHeader>
              <DialogTitle>{fields.extraUsage.text}</DialogTitle>
              <DialogDescription>
                On-demand usage lets you continue after reaching your plan’s included tokens. These
                plan controls are a preview: your choices are saved on this device and do not enable
                billing or enforce a spending limit.
              </DialogDescription>
            </DialogHeader>
          </DialogContent>
        </Dialog>
        <Dialog open={spendLimitOpen} onOpenChange={setSpendLimitOpen}>
          <DialogContent showClose>
            <form
              className="space-y-4"
              onSubmit={(event) => {
                event.preventDefault()
                if (reportingRate === null) return
                const value =
                  spendLimitDraft.trim() === '' ? null : Number(spendLimitDraft) / reportingRate
                if (value !== null && (!Number.isFinite(value) || value < 0)) return
                if (savePreferences({ spendLimit: value })) setSpendLimitOpen(false)
              }}
            >
              <DialogHeader>
                <DialogTitle className="text-sm font-medium leading-5">
                  Edit spend limit
                </DialogTitle>
                <DialogDescription>
                  Leave blank for no limit. This preview is saved on this device.
                </DialogDescription>
              </DialogHeader>
              <div className="flex flex-col gap-3">
                <label htmlFor="on-demand-spend-limit" className="vestry-type-small">
                  Monthly limit
                </label>
                <div className="relative">
                  <Input
                    id="on-demand-spend-limit"
                    className="h-8 py-1 pr-14 text-sm focus-visible:ring-1 focus-visible:ring-foreground/15 focus-visible:ring-offset-0"
                    type="number"
                    min="0"
                    step="0.01"
                    placeholder="No Limit"
                    aria-describedby="on-demand-spend-currency"
                    value={spendLimitDraft}
                    onChange={(event) => setSpendLimitDraft(event.target.value)}
                  />
                  <span
                    id="on-demand-spend-currency"
                    className="pointer-events-none absolute inset-y-0 right-3 flex items-center vestry-type-small text-muted-foreground"
                  >
                    {reportingCurrency ?? '—'}
                  </span>
                </div>
              </div>
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setSpendLimitOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm">
                  Save
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>
      </SettingsPage>
    </AiCurrencyProvider>
  )
}
