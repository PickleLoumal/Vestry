import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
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
import { type FormEvent, useEffect, useState } from 'react'
import { toast } from 'sonner'

type BackupMode = 'export' | 'restore'
type ReleasePrivacy = Awaited<
  ReturnType<NonNullable<typeof window.vestryDesktop>['getAppInfo']>
>['privacy']

export function PrivacyDiagnosticsPage() {
  const { me } = useUserAuth()
  const [preferences, setPreferences] = useState<TelemetryPreferences>(getTelemetryPreferences)
  const [savedPreferences, setSavedPreferences] =
    useState<TelemetryPreferences>(getTelemetryPreferences)
  const [queueSummary, setQueueSummary] = useState({ pending: 0, failed: 0 })
  const [saving, setSaving] = useState(false)
  const [backupMode, setBackupMode] = useState<BackupMode | null>(null)
  const [backupPassphrase, setBackupPassphrase] = useState('')
  const [backupPassphraseConfirmation, setBackupPassphraseConfirmation] = useState('')
  const [backupBusy, setBackupBusy] = useState(false)
  const [releasePrivacy, setReleasePrivacy] = useState<ReleasePrivacy | null>(null)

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

  useEffect(() => {
    const getAppInfo = window.vestryDesktop?.getAppInfo
    if (!getAppInfo) return
    void getAppInfo()
      .then((info) => setReleasePrivacy(info.privacy))
      .catch(() => undefined)
  }, [])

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
        toast.success('Encrypted backup exported', { description: result.filename })
      } else if (result.status === 'restored') {
        toast.success('Backup restored', { description: result.filename })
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
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white font-sans text-zinc-900">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Privacy and diagnostics', icon: SecurityCheckIcon }]}
      />
      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Privacy and diagnostics</h1>
            <p className="mt-2 text-sm leading-6 text-zinc-500">
              Your ledger and uploaded files are stored on this Mac. Cloud-dependent features only
              send the data needed to provide the request you choose to make.
            </p>
          </header>

          <section className="rounded-[16px] border border-zinc-200 p-4">
            <h2 className="text-sm font-medium text-zinc-900">When data leaves this device</h2>
            <div className="mt-2 space-y-2 text-sm leading-6 text-zinc-500">
              <p>
                AI conversations can send your prompt, selected financial context, and tool results
                to the AI provider configured in Vestry. Search and market-data features send their
                query or ticker symbols to the provider used for that request.
              </p>
              <p>
                Supabase handles sign-in, access validation, and feedback you explicitly submit.
                Product analytics and crash reporting are optional and remain disabled until you
                turn them on.
              </p>
            </div>
          </section>

          <section className="overflow-hidden rounded-[16px] border border-zinc-200">
            <div className="border-b border-zinc-200 px-4 py-3">
              <h2 className="text-sm font-medium text-zinc-900">Processing details</h2>
              <p className="mt-1 text-sm leading-6 text-zinc-500">
                Region and retention for providers you configure are controlled by that provider
                account. Vestry-operated diagnostics use the regions listed below.
              </p>
            </div>
            <DataFlowRow
              service="AI and embedding providers"
              purpose="Generate the response or embedding you request."
              data="Prompt, selected financial context, tool results, conversation state, or selected text."
              regionRetention="Your selected provider’s account region and retention settings."
              deletion="Delete the local conversation in Vestry and use the provider account’s activity or privacy controls for its copy."
            />
            <DataFlowRow
              service="Search and market-data providers"
              purpose="Return the search or quote you request."
              data="Search terms, ticker symbols, and minimum lookup parameters."
              regionRetention="The provider’s published processing regions and retention terms."
              deletion="Use the provider’s privacy controls; deleting Vestry history removes the local request record."
            />
            <DataFlowRow
              service="Supabase"
              purpose="Sign-in, access validation, and feedback you explicitly submit."
              data="Account identifiers, authentication events, and submitted feedback."
              regionRetention={`${releasePrivacy?.supabaseRegion ?? 'The project region stated in the published Privacy Notice'}; ${releasePrivacy?.supabaseRetention ?? 'the published retention schedule'}. Unsent queued feedback expires within seven days.`}
              deletion={`Delete queued feedback before submission, or use ${releasePrivacy?.privacyRequestUrl ?? 'the privacy-request method in the published Privacy Notice'} after submission.`}
            />
            <DataFlowRow
              service="Optional diagnostics"
              purpose="Measure feature reliability and diagnose crashes after you opt in."
              data="Allowlisted pseudonymous events to PostHog EU; scrubbed crash metadata to Sentry DE."
              regionRetention={`European Union for PostHog (${releasePrivacy?.posthogRetention ?? 'published retention schedule'}) and Germany for Sentry (${releasePrivacy?.sentryRetention ?? 'published retention schedule'}).`}
              deletion={`Turn either option off at any time and use ${releasePrivacy?.privacyRequestUrl ?? 'the privacy-request method in the published Privacy Notice'} for previously submitted data.`}
              last
            />
            {releasePrivacy?.privacyNoticeUrl ? (
              <div className="px-4 py-3 text-sm leading-6 text-zinc-500">
                Read the{' '}
                <a
                  className="font-medium text-zinc-800 underline underline-offset-2"
                  href={releasePrivacy.privacyNoticeUrl}
                  rel="noreferrer"
                  target="_blank"
                >
                  published Privacy Notice
                </a>
                .
              </div>
            ) : null}
          </section>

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
              description="Share scrubbed technical details when Vestry crashes. Screenshots, minidumps, local file paths, conversations, and free-form financial values are excluded."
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

          {window.vestryDesktop ? (
            <section className="divide-y divide-zinc-200 overflow-hidden rounded-[16px] border border-zinc-200">
              <ActionRow
                title="Export local data"
                description="Create a password-encrypted backup containing your local databases, uploaded files, automations, and encrypted provider credentials."
                action="Export backup"
                onClick={() => openBackupDialog('export')}
              />
              <ActionRow
                title="Restore local data"
                description="Import an encrypted Vestry backup. A verified safety snapshot is created before your current data is replaced."
                action="Restore backup"
                onClick={() => openBackupDialog('restore')}
              />
            </section>
          ) : null}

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
          <Button type="button" size="sm" disabled={!changed || saving} onClick={() => void save()}>
            {saving ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </footer>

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
                <DialogTitle className="text-xl font-medium tracking-[-0.025em]">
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
                  <span className="mb-2 block text-sm font-medium text-zinc-800">Passphrase</span>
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
                    <span className="mb-2 block text-sm font-medium text-zinc-800">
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
            <DialogFooter className="border-t border-zinc-100 px-6 py-4">
              <Button
                type="button"
                variant="outline"
                disabled={backupBusy}
                onClick={() => setBackupMode(null)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={backupBusy}>
                {backupBusy
                  ? backupMode === 'export'
                    ? 'Exporting…'
                    : 'Restoring…'
                  : backupMode === 'export'
                    ? 'Choose location'
                    : 'Choose backup'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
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

function DataFlowRow({
  service,
  purpose,
  data,
  regionRetention,
  deletion,
  last = false,
}: {
  service: string
  purpose: string
  data: string
  regionRetention: string
  deletion: string
  last?: boolean
}) {
  return (
    <div className={last ? 'px-4 py-4' : 'border-b border-zinc-200 px-4 py-4'}>
      <h3 className="text-sm font-medium text-zinc-900">{service}</h3>
      <dl className="mt-2 grid gap-2 text-sm leading-6 text-zinc-500 sm:grid-cols-[110px_1fr]">
        <dt className="font-medium text-zinc-700">Purpose</dt>
        <dd>{purpose}</dd>
        <dt className="font-medium text-zinc-700">Data</dt>
        <dd>{data}</dd>
        <dt className="font-medium text-zinc-700">Region / retention</dt>
        <dd>{regionRetention}</dd>
        <dt className="font-medium text-zinc-700">Deletion</dt>
        <dd>{deletion}</dd>
      </dl>
    </div>
  )
}
