import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { toastIcons } from '@/components/ui/toast-icons'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  type BetaFeedbackCategory,
  type BetaFeedbackContext,
  type BetaFeedbackReason,
  type BetaFeedbackSource,
  buildFeedbackDiagnostics,
  startBetaFeedbackQueue,
  submitBetaFeedback,
} from '@/lib/betaFeedback'
import {
  DEFAULT_TELEMETRY_CHOICES,
  captureTelemetryEvent,
  getTelemetryPreferences,
  hasTelemetryConsent,
  setTelemetryPreferences,
} from '@/lib/telemetry'
import { isLocalAppMode } from '@/shared/api/runtime'
import {
  AiChat02Icon,
  Bug01Icon,
  BulbIcon,
  CancelCircleIcon,
  HelpCircleIcon,
  MoreHorizontalIcon,
  PuzzleIcon,
  Wrench01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

const categoryDefinitions: Record<BetaFeedbackCategory, { label: string; icon: IconSvgElement }> = {
  bug: { label: 'Bug', icon: Bug01Icon },
  idea: { label: 'Product idea', icon: BulbIcon },
  question: { label: 'Question', icon: HelpCircleIcon },
  ai_response: { label: 'AI response', icon: AiChat02Icon },
  other: { label: 'Other', icon: MoreHorizontalIcon },
}

const categoryOptions = Object.entries(categoryDefinitions).map(([value, { label, icon }]) => ({
  value,
  label,
  icon: <HugeiconsIcon icon={icon} size={16} strokeWidth={1.6} aria-hidden />,
}))

const reasonDefinitions: Record<BetaFeedbackReason, { label: string; icon: IconSvgElement }> = {
  incorrect: { label: 'Incorrect', icon: CancelCircleIcon },
  unclear: { label: 'Unclear', icon: HelpCircleIcon },
  missing_context: { label: 'Missing context', icon: PuzzleIcon },
  tool_data_problem: { label: 'Data or tool problem', icon: Wrench01Icon },
  other: { label: 'Other', icon: MoreHorizontalIcon },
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
  const [includeDiagnostics, setIncludeDiagnostics] = useState(false)
  const [diagnostics, setDiagnostics] = useState<Record<string, unknown> | null>(null)
  const [message, setMessage] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const feedbackSession = useRef(0)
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
    const openFeedback = (event: Event) => {
      const detail = (event as CustomEvent<FeedbackOpenDetail>).detail ?? {}
      const nextSource = detail.source ?? 'help_menu'
      setSource(nextSource)
      setCategory(detail.category ?? (nextSource === 'thumbs_down' ? 'ai_response' : 'bug'))
      setReasons([])
      setContext(detail.context)
      setMessage('')
      setIncludeDiagnostics(false)
      setDiagnostics(null)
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
    setOpen(false)
    setSubmitting(false)
    const stopQueue = startBetaFeedbackQueue(authStatus === 'authed' ? me?.id : undefined)
    return () => {
      feedbackSession.current++
      stopQueue()
    }
  }, [authStatus, me?.id])

  useEffect(() => {
    if (!open || !includeDiagnostics) return
    let active = true
    void buildFeedbackDiagnostics().then(snapshot => {
      if (active) setDiagnostics(snapshot)
    }).catch(() => {
      if (active) setIncludeDiagnostics(false)
    })
    return () => { active = false }
  }, [open, includeDiagnostics, me?.id])

  async function submit() {
    if (!message.trim()) return
    const session = feedbackSession.current
    setSubmitting(true)
    try {
      const receipt = await submitBetaFeedback({
        category,
        source,
        reasons: category === 'ai_response' && reasons.length > 0 ? reasons : undefined,
        message,
        diagnostics: includeDiagnostics ? diagnostics : null,
        ownerId: me?.id ?? '',
        context: includeDiagnostics ? context : undefined,
      })
      if (session !== feedbackSession.current) return
      setOpen(false)
      toast.success(receipt.state === 'queued_offline' ? 'Feedback queued' : 'Feedback sent', {
        icon: receipt.state === 'queued_offline' ? toastIcons.queue : toastIcons.send,
        description:
          receipt.state === 'queued_offline'
            ? 'It will be sent automatically when the connection returns.'
            : `Reference ${receipt.shortId}`,
      })
    } catch (error) {
      if (session !== feedbackSession.current) return
      captureTelemetryEvent('feedback_failed', { error_code: 'feedback_submit_failed' })
      toast.error('Could not save feedback', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    } finally {
      if (session === feedbackSession.current) setSubmitting(false)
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
                provider. You can enable product analytics and crash reports separately.
                Collection starts after you save your choices.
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
                description="Share error types, stack locations, operation IDs and timings linked to your account."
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
          className="w-[min(560px,calc(100vw-32px))] gap-0 p-0 supports-[corner-shape:squircle]:rounded-[32.4px] sm:supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle]"
          overlayClassName="bg-zinc-950/30 backdrop-blur-[1px]"
          aria-describedby="beta-feedback-description"
        >
          <div className="p-6">
            <DialogHeader>
              <DialogTitle className="text-lg font-medium tracking-[-0.025em]">
                Send feedback
              </DialogTitle>
              <DialogDescription id="beta-feedback-description" className="mt-2 leading-6">
                Your feedback can be used to improve Leviathanvestry
              </DialogDescription>
            </DialogHeader>

            <div className="mt-6 space-y-5">
              <div className="block">
                <span className="mb-2 block text-sm font-medium text-strong">Type</span>
                <VestrySelection
                  id="beta-feedback-category"
                  ariaLabel="Feedback type"
                  value={category}
                  disabled={submitting}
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
                    {Object.entries(reasonDefinitions).map(([value, { label, icon }]) => {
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
                          className={`inline-flex h-6 items-center gap-1.5 rounded-full px-2.5 text-xs transition-colors ${
                            selected
                              ? 'bg-inverse text-inverse-foreground'
                              : 'bg-muted text-secondary-text hover:bg-surface-pressed'
                          }`}
                        >
                          <HugeiconsIcon icon={icon} size={13} strokeWidth={1.6} className="shrink-0" aria-hidden />
                          {label}
                        </button>
                      )
                    })}
                  </div>
                </fieldset>
              ) : null}

              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={includeDiagnostics} onChange={event => {
                  setDiagnostics(null)
                  setIncludeDiagnostics(event.target.checked)
                }} />
                Include technical diagnostics for this report
              </label>
              {includeDiagnostics && diagnostics && (
                <details className="text-sm">
                  <summary>Review diagnostic details</summary>
                  <pre className="max-h-40 overflow-auto whitespace-pre-wrap">{JSON.stringify({ ...diagnostics, ...context }, null, 2)}</pre>
                </details>
              )}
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
              disabled={submitting || !message.trim() || (includeDiagnostics && !diagnostics)}
              onClick={() => void submit()}
            >
              Submit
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
