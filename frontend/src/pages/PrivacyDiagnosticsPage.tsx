import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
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
import { Switch } from '@/components/ui/switch'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { listQueuedFeedback } from '@/lib/betaFeedback'
import {
  type TelemetryPreferences,
  getTelemetryPreferences,
  resetInstallationId,
  setTelemetryPreferences,
} from '@/lib/telemetry'
import { type FormEvent, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { ResetDataSetting } from './DangerZonePage'

type BackupMode = 'export' | 'restore'

export function PrivacyDiagnosticsPage() {
  const { me } = useUserAuth()
  const [preferences, setPreferences] = useState<TelemetryPreferences>(getTelemetryPreferences)
  const [queueError, setQueueError] = useState<string | null>(null)
  const [queueSummary, setQueueSummary] = useState({ pending: 0, failed: 0 })
  const [saving, setSaving] = useState(false)
  const [backupMode, setBackupMode] = useState<BackupMode | null>(null)
  const [backupPassphrase, setBackupPassphrase] = useState('')
  const [backupPassphraseConfirmation, setBackupPassphraseConfirmation] = useState('')
  const [backupBusy, setBackupBusy] = useState(false)

  async function refreshQueue() {
    if (!me?.id) return
    try {
      const items = await listQueuedFeedback(me.id)
      setQueueSummary({
        pending: items.filter((item) => item.state === 'pending').length,
        failed: items.filter((item) => item.state === 'failed').length,
      })
      setQueueError(null)
    } catch {
      setQueueError('Could not load feedback status')
    }
  }
  useEffect(() => {
    void refreshQueue()
  }, [me?.id])

  async function save(next: TelemetryPreferences) {
    setSaving(true)
    try {
      await setTelemetryPreferences(next)
      setPreferences(next)
    } catch (error) {
      toast.error('Could not save privacy preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      setSaving(false)
    }
  }

  function openBackupDialog(mode: BackupMode) {
    setBackupPassphrase('')
    setBackupPassphraseConfirmation('')
    setBackupMode(mode)
  }

  async function submitBackup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!backupMode || !window.vestryDesktop) return
    if (backupPassphrase.length < 12) {
      toast.error('Use a backup passphrase with at least 12 characters')
      return
    }
    if (backupMode === 'export' && backupPassphrase !== backupPassphraseConfirmation) {
      toast.error('Backup passphrases do not match')
      return
    }

    setBackupBusy(true)
    try {
      const result =
        backupMode === 'export'
          ? await window.vestryDesktop.exportDataBackup(backupPassphrase)
          : await window.vestryDesktop.restoreDataBackup(backupPassphrase)
      if (result.status === 'saved') {
        toast.success('Encrypted backup exported', {
          icon: toastIcons.download,
          description: result.filename,
        })
      } else if (result.status === 'restored') {
        toast.success('Backup restored', { icon: toastIcons.restore, description: result.filename })
      }
      if (result.status !== 'cancelled') setBackupMode(null)
    } catch (error) {
      toast.error(
        backupMode === 'export' ? 'Could not export backup' : 'Could not restore backup',
        {
          description: error instanceof Error ? error.message : 'Please try again.',
        }
      )
    } finally {
      setBackupBusy(false)
    }
  }

  return (
    <SettingsPage title={SETTINGS_PAGES.data.text}>
      <section className="space-y-3">
        <SettingsSectionTitle>Data sharing</SettingsSectionTitle>
        <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
          <SettingRow
            field={fields.analytics}
            description="Share pseudonymous feature usage. Screen contents and typing are excluded."
            checked={preferences.productAnalytics}
            disabled={saving}
            onCheckedChange={(productAnalytics) => void save({ ...preferences, productAnalytics })}
          />
          <SettingRow
            field={fields.crashes}
            description="Share account-linked errors and runtime diagnostics."
            checked={preferences.crashReports}
            disabled={saving}
            onCheckedChange={(crashReports) => void save({ ...preferences, crashReports })}
          />
        </div>
      </section>
      <section className="space-y-3">
        <SettingsSectionTitle>Feedback</SettingsSectionTitle>
        <div className={GROUPED_FORM_SURFACE_CLASS}>
          <SettingRow
            field={fields.diagnostics}
            description="Preselect diagnostics when you send feedback. You can remove them before sending."
            checked={preferences.includeDiagnosticsByDefault}
            disabled={saving}
            onCheckedChange={(includeDiagnosticsByDefault) =>
              void save({ ...preferences, includeDiagnosticsByDefault })
            }
          />
        </div>
      </section>
      {window.vestryDesktop && (
        <section className="space-y-3">
          <SettingsSectionTitle>Backup and restore</SettingsSectionTitle>
          <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
            <ActionRow
              field={fields.export}
              description="Save an encrypted backup of your databases, uploads, automations and provider credentials."
              action="Export backup"
              onClick={() => openBackupDialog('export')}
            />
            <ActionRow
              field={fields.restore}
              description="Replace local data from an encrypted backup. A safety snapshot is created first."
              action="Restore backup"
              onClick={() => openBackupDialog('restore')}
            />
          </div>
        </section>
      )}
      <section className="space-y-3">
        <SettingsSectionTitle>Diagnostics</SettingsSectionTitle>
        <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
          <ActionRow
            field={fields.installation}
            description="Reset this device's random identifier. Signed-in crash reports remain linked to your account."
            action="Reset ID"
            onClick={() => {
              resetInstallationId()
              toast.success('Installation ID reset', { icon: toastIcons.reset })
            }}
          />
          <ActionRow
            field={fields.feedback}
            description="Local feedback expires after seven days."
            status={queueError ?? `${queueSummary.pending} pending · ${queueSummary.failed} failed`}
            action="Refresh status"
            onClick={() => void refreshQueue()}
          />
        </div>
      </section>
      <ResetDataSetting />
      <Dialog
        open={backupMode !== null}
        onOpenChange={(open) => {
          if (!open && !backupBusy) setBackupMode(null)
        }}
      >
        <DialogContent
          className="w-[min(500px,calc(100vw-32px))] gap-0 rounded-[16px] p-0"
          overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
          aria-describedby="desktop-backup-description"
        >
          <form onSubmit={(event) => void submitBackup(event)}>
            <div className="p-6">
              <DialogHeader>
                <DialogTitle className="text-xl font-medium">
                  {backupMode === 'export' ? 'Export encrypted backup' : 'Restore encrypted backup'}
                </DialogTitle>
                <DialogDescription id="desktop-backup-description" className="mt-2 leading-6">
                  {backupMode === 'export'
                    ? 'Choose a passphrase you can enter on another Mac. Vestry cannot recover a forgotten backup passphrase.'
                    : 'Enter the passphrase used when this backup was exported. You will choose and confirm the backup file next.'}
                </DialogDescription>
              </DialogHeader>
              <div className="mt-6 space-y-4">
                <label className="block" htmlFor="desktop-backup-passphrase">
                  <span className="mb-2 block text-sm font-medium text-strong">Passphrase</span>
                  <Input
                    id="desktop-backup-passphrase"
                    type="password"
                    minLength={12}
                    maxLength={256}
                    autoComplete="new-password"
                    value={backupPassphrase}
                    disabled={backupBusy}
                    onChange={(event) => setBackupPassphrase(event.target.value)}
                  />
                </label>
                {backupMode === 'export' ? (
                  <label className="block" htmlFor="desktop-backup-passphrase-confirmation">
                    <span className="mb-2 block text-sm font-medium text-strong">
                      Confirm passphrase
                    </span>
                    <Input
                      id="desktop-backup-passphrase-confirmation"
                      type="password"
                      minLength={12}
                      maxLength={256}
                      autoComplete="new-password"
                      value={backupPassphraseConfirmation}
                      disabled={backupBusy}
                      onChange={(event) => setBackupPassphraseConfirmation(event.target.value)}
                    />
                  </label>
                ) : null}
              </div>
            </div>
            <DialogFooter className="border-t border-border-soft px-6 py-4">
              <Button
                type="button"
                variant="outline"
                disabled={backupBusy}
                onClick={() => setBackupMode(null)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={backupBusy}>
                {backupMode === 'export' ? 'Choose location' : 'Choose backup'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </SettingsPage>
  )
}

function SettingRow({
  field,
  description,
  checked,
  disabled,
  onCheckedChange,
}: {
  field: { id: string; text: string }
  description: string
  disabled: boolean
  checked: boolean
  onCheckedChange: (checked: boolean) => void
}) {
  return (
    <SettingsRow id={field.id}>
      <div>
        <SettingsRowTitle description={description}>{field.text}</SettingsRowTitle>
      </div>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        aria-label={field.text}
        disabled={disabled}
        className="focus-visible:ring-0 focus-visible:ring-offset-0"
      />
    </SettingsRow>
  )
}

function ActionRow({
  field,
  description,
  status,
  action,
  onClick,
}: {
  field: { id: string; text: string }
  description: string
  status?: string
  action: string
  onClick: () => void
}) {
  return (
    <SettingsRow id={field.id}>
      <div>
        <SettingsRowTitle description={description}>{field.text}</SettingsRowTitle>
        {status ? <p className="mt-1 text-xs text-muted-foreground">{status}</p> : null}
      </div>
      <Button type="button" variant="outline" size="sm" onClick={onClick}>
        {action}
      </Button>
    </SettingsRow>
  )
}
