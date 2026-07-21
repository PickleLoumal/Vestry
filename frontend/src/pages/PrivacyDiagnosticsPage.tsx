import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import { Switch } from '@/components/ui/switch'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { listQueuedFeedback, requestBetaFeedback } from '@/lib/betaFeedback'
import {
  type TelemetryPreferences,
  getTelemetryPreferences,
  resetInstallationId,
  setTelemetryPreferences,
} from '@/lib/telemetry'
import { SecurityCheckIcon } from '@hugeicons/core-free-icons'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

export function PrivacyDiagnosticsPage() {
  const { me } = useUserAuth()
  const [preferences, setPreferences] = useState<TelemetryPreferences>(getTelemetryPreferences)
  const [savedPreferences, setSavedPreferences] =
    useState<TelemetryPreferences>(getTelemetryPreferences)
  const [queueSummary, setQueueSummary] = useState({ pending: 0, failed: 0 })
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!me?.id) return
    void listQueuedFeedback(me.id)
      .then((items) =>
        setQueueSummary({
          pending: items.filter((item) => item.state === 'pending').length,
          failed: items.filter((item) => item.state === 'failed').length,
        })
      )
      .catch(() => setQueueSummary({ pending: 0, failed: 0 }))
  }, [me?.id])

  const changed = JSON.stringify(preferences) !== JSON.stringify(savedPreferences)

  async function save() {
    setSaving(true)
    try {
      await setTelemetryPreferences(preferences)
      setSavedPreferences(preferences)
      toast.success('Privacy preferences saved')
    } catch (error) {
      toast.error('Could not save privacy preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white font-sans text-zinc-900">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Privacy and diagnostics', icon: SecurityCheckIcon }]}
      />
      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Privacy and diagnostics</h1>
            <p className="mt-2 text-sm leading-6 text-zinc-500">
              Choose whether Vestry may share product analytics and crash reports. Financial data
              remains on this device.
            </p>
          </header>

          <section className="divide-y divide-zinc-200 overflow-hidden rounded-[16px] border border-zinc-200">
            <SettingRow
              title="Share product analytics"
              description="Share pseudonymous information about which Vestry features you use and whether they work as expected. Vestry never records your screen or what you type."
              checked={preferences.productAnalytics}
              onCheckedChange={(productAnalytics) =>
                setPreferences((current) => ({ ...current, productAnalytics }))
              }
            />
            <SettingRow
              title="Send crash reports"
              description="Share technical details when Vestry crashes so we can find and fix the problem. Your financial data and conversations are never included."
              checked={preferences.crashReports}
              onCheckedChange={(crashReports) =>
                setPreferences((current) => ({ ...current, crashReports }))
              }
            />
            <SettingRow
              title="Include diagnostics by default"
              description="Preselect diagnostics in the feedback form. You can still review and remove them before sending."
              checked={preferences.includeDiagnosticsByDefault}
              onCheckedChange={(includeDiagnosticsByDefault) =>
                setPreferences((current) => ({ ...current, includeDiagnosticsByDefault }))
              }
            />
          </section>

          <section className="divide-y divide-zinc-200 overflow-hidden rounded-[16px] border border-zinc-200">
            <ActionRow
              title="Report a problem"
              description="Send a bug, question, or product idea to the Vestry beta inbox."
              action="Send feedback"
              onClick={() => requestBetaFeedback('settings')}
            />
            <ActionRow
              title="Pseudonymous installation ID"
              description="Reset the pseudonymous ID this device uses for product analytics and crash reports."
              action="Reset ID"
              onClick={() => {
                resetInstallationId()
                toast.success('Pseudonymous installation ID reset')
              }}
            />
            <ActionRow
              title="Queued feedback"
              description="Local feedback is deleted after at most seven days."
              status={`${queueSummary.pending} waiting to retry · ${queueSummary.failed} permanently rejected`}
              action="Refresh"
              onClick={() =>
                me?.id &&
                void listQueuedFeedback(me.id).then((items) =>
                  setQueueSummary({
                    pending: items.filter((item) => item.state === 'pending').length,
                    failed: items.filter((item) => item.state === 'failed').length,
                  })
                )
              }
            />
          </section>
        </div>
      </main>
      <footer className="shrink-0 border-t border-zinc-200 bg-white px-8 py-3 lg:px-16">
        <div className="mx-auto flex w-full max-w-4xl items-center justify-end">
          <Button
            type="button"
            size="sm"
            disabled={!changed || saving}
            onClick={() => void save()}
          >
            {saving ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </footer>
    </div>
  )
}

function SettingRow({
  title,
  description,
  checked,
  onCheckedChange,
}: {
  title: string
  description: string
  checked: boolean
  onCheckedChange: (checked: boolean) => void
}) {
  return (
    <div className="grid min-h-16 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
      <div>
        <SettingsRowTitle description={description}>{title}</SettingsRowTitle>
      </div>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        aria-label={title}
        className="focus-visible:ring-0 focus-visible:ring-offset-0"
      />
    </div>
  )
}

function ActionRow({
  title,
  description,
  status,
  action,
  onClick,
}: {
  title: string
  description: string
  status?: string
  action: string
  onClick: () => void
}) {
  return (
    <div className="grid min-h-16 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
      <div>
        <SettingsRowTitle description={description}>{title}</SettingsRowTitle>
        {status ? <p className="mt-1 text-xs text-zinc-500">{status}</p> : null}
      </div>
      <Button type="button" variant="outline" size="sm" className="w-28" onClick={onClick}>
        {action}
      </Button>
    </div>
  )
}
