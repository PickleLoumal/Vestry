import { SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { Button } from '@/components/ui/Button'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import type {
  DesktopUpdatePreferences,
  DesktopUpdateSettings,
  DesktopUpdateStatus,
} from '@/types/vestry-desktop'
import { useEffect, useState } from 'react'

const actionLabels: Record<DesktopUpdateStatus['phase'], string> = {
  idle: fields.checkUpdates.text,
  failed: fields.checkUpdates.text,
  available: 'Download update',
  ready: 'Restart to Update',
  checking: 'Checking…',
  downloading: 'Downloading…',
  staging: 'Preparing update…',
  draining: 'Restarting…',
  'handing-off': 'Restarting…',
}

const nativeActionLabels: typeof actionLabels = {
  ...actionLabels,
  available: 'Show Update…',
  ready: 'Show Update…',
  checking: 'Show Update…',
  downloading: 'Show Update…',
  staging: 'Show Update…',
}

const unavailableLabels: Record<NonNullable<DesktopUpdateSettings['unavailableReason']>, string> = {
  development: 'Automatic updates are disabled in development builds.',
  disabled: 'Automatic updates are disabled in this installation.',
  'initialization-failed':
    'The update service could not start. Retry now, or Vestry will try again automatically.',
}

function unavailableMessage(reason: DesktopUpdateSettings['unavailableReason']) {
  return unavailableLabels[reason ?? 'initialization-failed']
}

export function UpdateSettings() {
  const desktop = window.vestryDesktop
  const [preferences, setPreferences] = useState<DesktopUpdateSettings | null>(null)
  const [status, setStatus] = useState<DesktopUpdateStatus | null>(null)
  const [saving, setSaving] = useState(false)
  const [acting, setActing] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!desktop?.getUpdatePreferences) return
    let active = true
    const applyStatus = (next: DesktopUpdateStatus) => {
      if (active)
        setStatus((current) => (current && current.sequence > next.sequence ? current : next))
    }
    const unsubscribe = desktop.onUpdateStatus(applyStatus)
    const unsubscribePreferences = desktop.onUpdatePreferences?.((value) => {
      if (active) setPreferences(value)
    })
    void Promise.all([desktop.getUpdatePreferences(), desktop.getUpdateStatus()])
      .then(([next, current]) => {
        if (active) {
          setPreferences(next)
          applyStatus(current)
        }
      })
      .catch(() => {
        if (active) setError('Could not load update settings. Try again.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
      unsubscribe()
      unsubscribePreferences?.()
    }
  }, [desktop])

  // Background initialization recovery must also unlock an already-open page.
  useEffect(() => {
    if (
      !desktop ||
      preferences?.unavailableReason !== 'initialization-failed' ||
      status?.phase !== 'idle'
    )
      return
    let active = true
    void desktop
      .getUpdatePreferences()
      .then((next) => {
        if (active) {
          setPreferences(next)
          if (next.supported) setError(null)
        }
      })
      .catch(() => {
        /* The explicit Retry action remains available. */
      })
    return () => {
      active = false
    }
  }, [desktop, preferences?.unavailableReason, status?.phase])

  async function save(change: Partial<DesktopUpdatePreferences>) {
    if (!desktop || !preferences?.supported || saving) return
    setSaving(true)
    setError(null)
    try {
      const { autoCheck, autoDownload, channel } = preferences
      setPreferences(
        await desktop.setUpdatePreferences({ autoCheck, autoDownload, channel, ...change })
      )
    } catch {
      setError('Could not save update settings. Please try again.')
    } finally {
      setSaving(false)
    }
  }

  async function check() {
    if (!desktop || acting) return
    setActing(true)
    setError(null)
    try {
      if (status?.phase === 'ready' && !desktop.nativeUpdateUI) await desktop.installUpdate()
      else {
        await desktop.checkForUpdates()
        setPreferences(await desktop.getUpdatePreferences())
      }
    } catch {
      setError('Could not check for updates. Please try again.')
    } finally {
      setActing(false)
    }
  }

  if (!desktop) return null
  const disabled = !preferences?.supported || saving
  const retryable = !preferences || preferences.unavailableReason === 'initialization-failed'
  const busy = status && !['idle', 'failed', 'available', 'ready'].includes(status.phase)
  const channelBusy = busy || status?.phase === 'ready'
  const nativeWindow = Boolean(desktop.nativeUpdateUI)
  const installing = status?.phase === 'draining' || status?.phase === 'handing-off'
  const labels = nativeWindow ? nativeActionLabels : actionLabels
  const action = !loading && retryable ? 'Retry update check' : labels[status?.phase ?? 'idle']

  return (
    <section className="space-y-3" aria-labelledby="settings-updates-title">
      <SettingsSectionTitle id="settings-updates-title">Updates</SettingsSectionTitle>
      <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
        <SettingsRow id={fields.autoCheckUpdates.id}>
          <SettingsRowTitle>{fields.autoCheckUpdates.text}</SettingsRowTitle>
          <Switch
            aria-label={fields.autoCheckUpdates.text}
            checked={preferences?.autoCheck ?? false}
            disabled={disabled}
            onCheckedChange={(autoCheck) => void save({ autoCheck })}
          />
        </SettingsRow>
        <SettingsRow id={fields.autoDownloadUpdates.id}>
          <SettingsRowTitle>{fields.autoDownloadUpdates.text}</SettingsRowTitle>
          <Switch
            aria-label={fields.autoDownloadUpdates.text}
            checked={preferences?.autoDownload ?? false}
            disabled={disabled}
            onCheckedChange={(autoDownload) => void save({ autoDownload })}
          />
        </SettingsRow>
        <SettingsRow id={fields.releaseChannel.id}>
          <SettingsRowTitle>{fields.releaseChannel.text}</SettingsRowTitle>
          <div className="flex flex-wrap items-center gap-3 sm:justify-end">
            <VestrySelection
              value={preferences?.channel ?? ''}
              ariaLabel={fields.releaseChannel.text}
              disabled={disabled || Boolean(channelBusy)}
              onValueChange={(channel) =>
                void save({ channel: channel === 'stable' ? 'stable' : 'beta' })
              }
              options={[
                { value: 'stable', label: 'Production' },
                { value: 'beta', label: 'Beta' },
              ]}
              triggerClassName="h-8 w-auto shrink-0 rounded-[9px] px-2.5"
            />
            <Button
              id={fields.checkUpdates.id}
              variant="outline"
              size="sm"
              disabled={
                loading ||
                saving ||
                (!preferences?.supported && !retryable) ||
                acting ||
                (nativeWindow ? installing : Boolean(busy))
              }
              onClick={() => void check()}
            >
              {action}
            </Button>
          </div>
        </SettingsRow>
      </div>
      {preferences && !preferences.supported && (
        <p className="text-sm text-muted-foreground">
          {unavailableMessage(preferences.unavailableReason)}
        </p>
      )}
      {status?.phase === 'available' && (
        <output className="block text-sm text-muted-foreground">
          Vestry {status.version} is available to download.
        </output>
      )}
      {(error || status?.phase === 'failed') && (
        <p role="alert" className="text-sm text-destructive">
          {error ?? 'The update failed. Please try again.'}
        </p>
      )}
    </section>
  )
}
