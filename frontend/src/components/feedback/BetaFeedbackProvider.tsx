import { toastIcons } from '@/components/ui/toast-icons'
import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  type BetaFeedbackCategory,
  type BetaFeedbackContext,
  type BetaFeedbackReason,
  type BetaFeedbackSource,
  flushBetaFeedbackQueue,
  previewFeedbackDiagnostics,
  pruneExpiredBetaFeedbackQueue,
  submitBetaFeedback,
} from '@/lib/betaFeedback'
import {
  captureTelemetryEvent,
  DEFAULT_TELEMETRY_CHOICES,
  getTelemetryPreferences,
  hasTelemetryConsent,
  setTelemetryPreferences,
} from '@/lib/telemetry'
import { isLocalAppMode } from '@/shared/api/runtime'
import { type ReactNode, useEffect, useState } from 'react'
import { toast } from 'sonner'

const categoryLabels: Record<BetaFeedbackCategory, string> = {
  bug: 'Bug',
  idea: 'Product idea',
  question: 'Question',
  ai_response: 'AI response',
  other: 'Other',
}

const categoryOptions = (
  Object.entries(categoryLabels) as Array<[BetaFeedbackCategory, string]>
).map(([value, label]) => ({ value, label }))

const reasonLabels: Record<BetaFeedbackReason, string> = {
  incorrect: 'Incorrect',
  unclear: 'Unclear',
  missing_context: 'Missing context',
  tool_data_problem: 'Data or tool problem',
  other: 'Other',
}

interface FeedbackOpenDetail {
  source?: BetaFeedbackSource
  category?: BetaFeedbackCategory
  context?: BetaFeedbackContext
}

export function BetaFeedbackProvider({ children }: { children: ReactNode }) {
  const { status: authStatus, me } = useUserAuth()
  const [open, setOpen] = useState(false)
  const [source, setSource] = useState<BetaFeedbackSource>('help_menu')
  const [category, setCategory] = useState<BetaFeedbackCategory>('bug')
  const [reasons, setReasons] = useState<BetaFeedbackReason[]>([])
  const [context, setContext] = useState<BetaFeedbackContext | undefined>()
  const [message, setMessage] = useState('')
  const [allowContact, setAllowContact] = useState(false)
  const [includeDiagnostics, setIncludeDiagnostics] = useState(
    getTelemetryPreferences().includeDiagnosticsByDefault
  )
  const [diagnosticPreview, setDiagnosticPreview] = useState<Record<string, unknown> | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [privacyOpen, setPrivacyOpen] = useState(false)
  const [privacyPreferences, setPrivacyPreferences] = useState(() =>
    hasTelemetryConsent() ? getTelemetryPreferences() : { ...DEFAULT_TELEMETRY_CHOICES }
  )
  const [privacySaving, setPrivacySaving] = useState(false)

  useEffect(() => {
    const shouldOpen =
      authStatus === 'authed' &&
      (isLocalAppMode() || Boolean(window.vestryDesktop)) &&
      !hasTelemetryConsent()
    setPrivacyOpen(shouldOpen)
  }, [authStatus])

  useEffect(() => {
    const prune = () => void pruneExpiredBetaFeedbackQueue().catch(() => undefined)
    prune()
    const pruneTimer = window.setInterval(prune, 60 * 60 * 1000)
    return () => window.clearInterval(pruneTimer)
  }, [])

  useEffect(() => {
    const openFeedback = (event: Event) => {
      const detail = (event as CustomEvent<FeedbackOpenDetail>).detail ?? {}
      const nextSource = detail.source ?? 'help_menu'
      setSource(nextSource)
      setCategory(detail.category ?? (nextSource === 'thumbs_down' ? 'ai_response' : 'bug'))
      setReasons([])
      setContext(detail.context)
      setMessage('')
      setDiagnosticPreview(null)
      setIncludeDiagnostics(getTelemetryPreferences().includeDiagnosticsByDefault)
      setOpen(true)
      captureTelemetryEvent('feedback_opened', { feature_area: nextSource })
    }
    window.addEventListener('vestry:open-feedback', openFeedback)
    const unsubscribe = window.vestryDesktop?.onReportProblem(() => {
      window.dispatchEvent(
        new CustomEvent('vestry:open-feedback', { detail: { source: 'help_menu' } })
      )
    })
    return () => {
      window.removeEventListener('vestry:open-feedback', openFeedback)
      unsubscribe?.()
    }
  }, [])

  useEffect(() => {
    if (authStatus !== 'authed' || !me?.id) return
    const flush = () => void flushBetaFeedbackQueue(me.id).catch(() => undefined)
    window.addEventListener('online', flush)
    flush()
    const retryTimer = window.setInterval(flush, 60_000)
    return () => {
      window.removeEventListener('online', flush)
      window.clearInterval(retryTimer)
    }
  }, [authStatus, me?.id])

  useEffect(() => {
    if (!includeDiagnostics) {
      setDiagnosticPreview(null)
      return
    }
    void previewFeedbackDiagnostics()
      .then(setDiagnosticPreview)
      .catch(() =>
        setDiagnosticPreview({
          schema_version: 1,
          status: 'Preview unavailable',
        })
      )
  }, [includeDiagnostics])

  async function submit() {
    if (!message.trim()) return
    setSubmitting(true)
    try {
      const receipt = await submitBetaFeedback({
        category,
        source,
        reasons: category === 'ai_response' && reasons.length > 0 ? reasons : undefined,
        message,
        allowContact,
        includeDiagnostics,
        ownerId: me?.id ?? '',
        context,
      })
      setOpen(false)
      toast.success(receipt.state === 'queued_offline' ? 'Feedback queued' : 'Feedback sent', {
        icon: receipt.state === 'queued_offline' ? toastIcons.queue : toastIcons.send,
        description:
          receipt.state === 'queued_offline'
            ? 'It will be sent automatically when the connection returns.'
            : `Reference ${receipt.shortId}`,
      })
    } catch (error) {
      captureTelemetryEvent('feedback_failed', { error_code: 'feedback_submit_failed' })
      toast.error('Could not save feedback', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      setSubmitting(false)
    }
  }

  async function acceptPrivacyNotice() {
    setPrivacySaving(true)
    try {
      await setTelemetryPreferences(privacyPreferences)
      setPrivacyOpen(false)
    } catch (error) {
      toast.error('Could not save privacy preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      setPrivacySaving(false)
    }
  }

  return (
    <>
      {children}

      <Dialog open={authStatus === 'authed' && privacyOpen} onOpenChange={() => undefined}>
        <DialogContent
          className="w-[min(520px,calc(100vw-32px))] gap-0 rounded-[16px] p-0"
          overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
          aria-describedby={undefined}
        >
          <div className="p-6">
            <DialogHeader>
              <DialogTitle className="text-xl font-medium tracking-[-0.025em]">
                Privacy and diagnostics
              </DialogTitle>
              <DialogDescription className="mt-2 leading-6">
                Your ledger is stored on this Mac. When you use AI, search, or market-data features,
                Vestry sends the prompt and context needed for that request to your selected
                provider. Product analytics and crash reports are selected by default. You can turn either off before continuing; collection starts after you save these choices.
              </DialogDescription>
            </DialogHeader>
            <div className="mt-6">
              <PreferenceRow
                title="Share product analytics"
                description="Share pseudonymous information about which Vestry features you use and whether they work as expected. Vestry never records your screen or what you type."
                checked={privacyPreferences.productAnalytics}
                onCheckedChange={(checked) =>
                  setPrivacyPreferences((current) => ({ ...current, productAnalytics: checked }))
                }
              />
              <PreferenceRow
                title="Send crash reports"
                description="Share errors, runtime traces, and structured logs linked to your account, including tool call IDs, timings, file paths, and stack traces. Credentials, conversation bodies, screenshots, and minidumps are excluded."
                checked={privacyPreferences.crashReports}
                onCheckedChange={(checked) =>
                  setPrivacyPreferences((current) => ({ ...current, crashReports: checked }))
                }
              />
            </div>
          </div>
          <DialogFooter className="border-t border-border-soft px-6 py-4">
            <Button
              type="button"
              disabled={privacySaving}
              onClick={() => void acceptPrivacyNotice()}
            >
              Continue
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={open} onOpenChange={(next) => !submitting && setOpen(next)}>
        <DialogContent
          className="w-[min(560px,calc(100vw-32px))] gap-0 rounded-[16px] p-0"
          overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
          aria-describedby="beta-feedback-description"
        >
          <div className="p-6">
            <DialogHeader>
              <DialogTitle className="text-lg font-medium tracking-[-0.025em]">
                Send feedback
              </DialogTitle>
              <DialogDescription id="beta-feedback-description" className="mt-2 leading-6">
                Feedback is stored in the Vestry beta service. Avoid including account numbers,
                credentials, or other sensitive information.
              </DialogDescription>
            </DialogHeader>

            <div className="mt-6 space-y-5">
              <div className="block">
                <span className="mb-2 block text-sm font-medium text-strong">Type</span>
                <VestrySelection
                  id="beta-feedback-category"
                  ariaLabel="Feedback type"
                  value={category}
                  disabled={source === 'thumbs_down'}
                  options={categoryOptions}
                  onValueChange={(value) => setCategory(value as BetaFeedbackCategory)}
                  triggerClassName="h-9 rounded-lg text-sm"
                />
              </div>

              {category === 'ai_response' ? (
                <fieldset>
                  <legend className="mb-2 text-sm font-medium text-strong">
                    What went wrong?
                  </legend>
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(reasonLabels).map(([value, label]) => {
                      const selected = reasons.includes(value as BetaFeedbackReason)
                      return (
                        <button
                          key={value}
                          type="button"
                          aria-pressed={selected}
                          onClick={() =>
                            setReasons((current) => {
                              const next = value as BetaFeedbackReason
                              return current.includes(next)
                                ? current.filter((item) => item !== next)
                                : [...current, next]
                            })
                          }
                          className={`inline-flex h-6 items-center rounded-full px-2.5 text-xs transition-colors ${
                            selected
                              ? 'bg-inverse text-inverse-foreground'
                              : 'bg-muted text-secondary-text hover:bg-surface-pressed'
                          }`}
                        >
                          {label}
                        </button>
                      )
                    })}
                  </div>
                </fieldset>
              ) : null}

              <label className="block" htmlFor="beta-feedback-details">
                <span className="mb-2 block text-sm font-medium text-strong">Details</span>
                <Textarea
                  id="beta-feedback-details"
                  value={message}
                  onChange={(event) => setMessage(event.target.value)}
                  maxLength={5000}
                  placeholder="Describe the problem, idea, or expected result."
                  className="min-h-32 resize-none border-border focus-visible:ring-border-strong"
                />
              </label>

              <div className="space-y-1">
                <PreferenceRow
                  title="Include diagnostics"
                  description="Attach app and error details. When crash reporting is enabled, also send this feedback text and available session/tool IDs to Sentry for investigation."
                  checked={includeDiagnostics}
                  onCheckedChange={setIncludeDiagnostics}
                />
                {includeDiagnostics && diagnosticPreview ? (
                  <details className="rounded-lg bg-surface-soft px-3 py-2 text-xs text-muted-foreground">
                    <summary className="cursor-pointer select-none font-medium text-secondary-text">
                      Preview diagnostics
                    </summary>
                    <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-all font-mono">
                      {JSON.stringify(diagnosticPreview, null, 2)}
                    </pre>
                  </details>
                ) : null}
                <PreferenceRow
                  title="May we contact you?"
                  description="Allow Vestry to follow up using the email on your account."
                  checked={allowContact}
                  onCheckedChange={setAllowContact}
                />
              </div>
            </div>
          </div>
          <DialogFooter className="flex-row items-center justify-end gap-2 px-6 py-4 sm:space-x-0">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={submitting}
              onClick={() => setOpen(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={submitting || !message.trim()}
              onClick={() => void submit()}
            >
              Send feedback
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

function PreferenceRow({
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
    <div className="flex items-center justify-between gap-6 py-1.5">
      <div className="min-w-0">
        <p className="text-sm font-medium text-strong">{title}</p>
        <p className="mt-0.5 text-xs leading-5 text-muted-foreground">{description}</p>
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
