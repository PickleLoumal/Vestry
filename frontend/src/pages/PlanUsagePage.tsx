import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { AiCurrencyProvider, AiMoney } from '@/components/settings/AiCost'
import { PlanUsageCard } from '@/components/settings/PlanUsageCard'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { DEMO_PLANS } from '@/components/settings/demoPlans'
import {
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
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { Calendar03Icon, PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { toast } from 'sonner'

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
  const planInfo = DEMO_PLANS[2]
  const [usageInfoOpen, setUsageInfoOpen] = useState(false)
  const conversion = useAiReportingCurrency()
  const { currency: reportingCurrency, rate: reportingRate } = conversion
  const [spendLimitOpen, setSpendLimitOpen] = useState(false)
  const [spendLimitDraft, setSpendLimitDraft] = useState('')
  const currentMonth = today.slice(0, 7)
  const requestedMonth = selectedMonth ?? currentMonth
  const query = usePlanUsage(requestedMonth, today, timezone)
  const data = query.data?.response
  const plan = { ...planInfo, tokenLimit: data?.monthly_token_limit ?? 0 }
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
  const resetDate = `${shiftUsageMonth(currentMonth, 1)}-01`
  const cycleResetDate = `${shiftUsageMonth(month, 1)}-01`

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

          <PlanUsageCard
            query={query}
            today={today}
            extraUsage={extraUsage}
            canEnableExtraUsage={Boolean(me?.id)}
            onEnableExtraUsage={() => savePreferences({ extraUsage: true })}
          />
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
