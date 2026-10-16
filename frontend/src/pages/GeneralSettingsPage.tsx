import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { getTimezoneDisplayParts } from '@/components/profile/timezoneDisplay'
import { MenuBarSetting } from '@/components/settings/MenuBarSetting'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { useListAccountsAccountsGet, useUpdateLedgerLedgersLedgerIdPatch } from '@/shared/api'
import currencyCodes from '@/shared/currency-codes.json'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQueryClient } from '@tanstack/react-query'
import { useTheme } from 'next-themes'
import { Suspense, lazy, useState } from 'react'
import { toast } from 'sonner'

const loadTimezoneDialog = () => import('@/components/profile/TimezoneMapSelectDialog')
const TimezoneMapSelectDialog = lazy(() =>
  loadTimezoneDialog().then((module) => ({ default: module.TimezoneMapSelectDialog }))
)

const groupClass = `${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`

export function GeneralSettingsPage() {
  const { me, updateProfile } = useUserAuth()
  const { theme = 'system', setTheme } = useTheme()
  const { currency, ledger } = useReportingCurrency()
  const accounts = useListAccountsAccountsGet().data?.data ?? []
  const updateLedger = useUpdateLedgerLedgersLedgerIdPatch()
  const client = useQueryClient()
  const [timezoneOpen, setTimezoneOpen] = useState(false)
  const [timezoneSaving, setTimezoneSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const timezone = me?.timezone ?? ''
  const display = getTimezoneDisplayParts(timezone)
  const userCurrencies = [
    ...new Set(
      [currency, ...accounts.map((account) => account.currency_code)].filter(
        (code): code is string => Boolean(code)
      )
    ),
  ]

  async function saveTimezone(value: string) {
    if (!me || value === timezone) return
    setTimezoneSaving(true)
    setError(null)
    try {
      await updateProfile({
        username: me.username,
        displayName: me.displayName,
        avatarUrl: me.avatarUrl,
        timezone: value,
      })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not save timezone')
    } finally {
      setTimezoneSaving(false)
    }
  }

  async function saveCurrency(value: string) {
    if (!ledger || value === currency) return
    setError(null)
    try {
      const updated = await updateLedger.mutateAsync({
        ledgerId: ledger.id,
        data: { reporting_currency: value },
      })
      client.setQueriesData<{ items: (typeof ledger)[] }>(
        { queryKey: ['/ledgers'] },
        (current) =>
          current && {
            ...current,
            items: current.items.map((item) => (item.id === updated.id ? updated : item)),
          }
      )
      void client.invalidateQueries({ queryKey: ['/ledgers'] })
      void invalidateLedgerDerivedQueries(client, { reset: true })
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : 'Could not save reporting currency'
      setError(message)
      toast.error(message)
    }
  }

  return (
    <SettingsPage title={SETTINGS_PAGES.general.text}>
      <section className="space-y-3">
        <SettingsSectionTitle>Appearance</SettingsSectionTitle>
        <div className={groupClass}>
          <SettingsRow id={fields.appearance.id}>
            <SettingsRowTitle>{fields.appearance.text}</SettingsRowTitle>
            <VestrySelection
              value={theme}
              onValueChange={setTheme}
              ariaLabel={fields.appearance.text}
              options={[
                { value: 'light', label: 'Light' },
                { value: 'dark', label: 'Dark' },
                { value: 'system', label: 'System' },
              ]}
              triggerClassName="h-8 w-36 shrink-0 rounded-[9px] px-2.5"
            />
          </SettingsRow>
        </div>
      </section>
      <section className="space-y-3">
        <SettingsSectionTitle>Regional preferences</SettingsSectionTitle>
        <div className={groupClass}>
          <SettingsRow id={fields.timezone.id}>
            <SettingsRowTitle>{fields.timezone.text}</SettingsRowTitle>
            <button
              type="button"
              disabled={!me || timezoneSaving}
              onPointerEnter={() => {
                void loadTimezoneDialog().catch(() => {})
              }}
              onFocus={() => {
                void loadTimezoneDialog().catch(() => {})
              }}
              onClick={() => setTimezoneOpen(true)}
              aria-label={fields.timezone.text}
              className="flex h-8 items-center justify-end gap-2 rounded-[9px] border border-border px-2.5 text-[13px] hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:opacity-50"
            >
              <span className="tabular-nums text-subtle">{display.offset}</span>
              <span>{display.location}</span>
              <HugeiconsIcon icon={ArrowDown01Icon} size={13} strokeWidth={1.7} aria-hidden />
            </button>
          </SettingsRow>
          <SettingsRow id={fields.currency.id}>
            <SettingsRowTitle>{fields.currency.text}</SettingsRowTitle>
            <CurrencyPicker
              id="general-reporting-currency"
              currencyCodes={currencyCodes}
              value={currency ?? ''}
              userCurrencyCodes={userCurrencies}
              variant="settings"
              triggerClassName="h-8 rounded-[9px] px-2.5"
              onValueChange={(value) => void saveCurrency(value)}
              disabled={!ledger || updateLedger.isPending}
            />
          </SettingsRow>
        </div>
      </section>
      {window.vestryDesktop && (
        <section className="space-y-3">
          <SettingsSectionTitle>Desktop behavior</SettingsSectionTitle>
          <div className={groupClass}>
            <MenuBarSetting />
          </div>
        </section>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {timezoneOpen && (
        <Suspense fallback={null}>
          <TimezoneMapSelectDialog
            open={timezoneOpen}
            value={timezone}
            onOpenChange={setTimezoneOpen}
            onValueChange={(value) => void saveTimezone(value)}
          />
        </Suspense>
      )}
    </SettingsPage>
  )
}
