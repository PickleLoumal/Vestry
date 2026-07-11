import { VestryLogo } from '@/components/brand/VestryLogo'
import { Button } from '@/components/ui/Button'
import { UserApiError } from '@/lib/userClient'
import ChatPage, { type ChatInteractionState } from '@/pages/ChatPage'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { OnboardingDraftCard } from './OnboardingDraftCard'
import { useOnboarding } from './OnboardingGate'
import { normalizeOnboardingState, onboardingApi } from './api'
import {
  ONBOARDING_STEPS,
  type OnboardingDraft,
  type OnboardingState,
  type OnboardingStep,
  type OnboardingStepState,
} from './types'

const STEP_META: Record<OnboardingStep, { shortLabel: string; title: string; prompt: string }> = {
  profile_goals: {
    shortLabel: 'Style & goals',
    title: 'How should Vestry work with you?',
    prompt: 'Describe the decisions you care about and how you prefer advice to be explained.',
  },
  accounts: {
    shortLabel: 'Accounts',
    title: 'Build your opening balance sheet',
    prompt: 'Tell Vestry about your accounts in plain language. You can edit every row here.',
  },
  categories: {
    shortLabel: 'Categories',
    title: 'Shape your category system',
    prompt: 'Keep the useful defaults, then rename, add, or remove categories as you talk.',
  },
  budget: {
    shortLabel: 'Budget',
    title: 'Set a monthly operating plan',
    prompt: 'Share your income, fixed costs, and savings intent so Vestry can model the month.',
  },
}

function stateFromConflict(error: unknown): OnboardingState | null {
  if (!(error instanceof UserApiError) || error.status !== 409) return null
  const body = error.body
  if (!body || typeof body !== 'object' || !('detail' in body)) return null
  const detail = (body as { detail?: unknown }).detail
  if (!detail || typeof detail !== 'object' || !('state' in detail)) return null
  const state = (detail as { state?: unknown }).state
  if (!state || typeof state !== 'object') return null
  try {
    return normalizeOnboardingState(state as Parameters<typeof normalizeOnboardingState>[0])
  } catch {
    return null
  }
}

function onboardingErrorMessage(error: unknown, fallback: string) {
  if (error instanceof UserApiError) {
    const detail =
      error.body && typeof error.body === 'object' && 'detail' in error.body
        ? (error.body as { detail?: unknown }).detail
        : null
    if (detail && typeof detail === 'object' && 'message' in detail) {
      return String((detail as { message?: unknown }).message ?? fallback)
    }
  }
  return error instanceof Error ? error.message : fallback
}

function currentStepState(state: OnboardingState): OnboardingStepState | null {
  return state.steps.find((item) => item.step === state.currentStep) ?? null
}

function OnboardingProgress({ state }: { state: OnboardingState }) {
  return (
    <ol className="grid min-w-0 flex-1 grid-cols-4 gap-1.5" aria-label="Onboarding progress">
      {ONBOARDING_STEPS.map((step, index) => {
        const stepState = state.steps.find((candidate) => candidate.step === step)
        const confirmed = stepState?.status === 'confirmed'
        const current = state.currentStep === step
        return (
          <li key={step} className="min-w-0">
            <div
              className={
                confirmed
                  ? 'h-1 rounded-full bg-zinc-900'
                  : current
                    ? 'h-1 rounded-full bg-zinc-500'
                    : 'h-1 rounded-full bg-zinc-200'
              }
              aria-hidden
            />
            <div className="mt-2 flex min-w-0 items-center gap-1.5">
              <span
                className={
                  confirmed
                    ? 'inline-flex size-4 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-white'
                    : current
                      ? 'inline-flex size-4 shrink-0 items-center justify-center rounded-full border border-zinc-500 text-[9px] font-semibold text-zinc-700'
                      : 'inline-flex size-4 shrink-0 items-center justify-center rounded-full border border-zinc-200 text-[9px] font-medium text-zinc-400'
                }
              >
                {confirmed ? (
                  <HugeiconsIcon icon={Tick02Icon} size={9} strokeWidth={2.5} aria-hidden />
                ) : (
                  index + 1
                )}
              </span>
              <span
                className={
                  current
                    ? 'truncate text-[11px] font-medium text-zinc-900'
                    : 'truncate text-[11px] text-zinc-400'
                }
                aria-current={current ? 'step' : undefined}
              >
                {STEP_META[step].shortLabel}
              </span>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function CompletionSummary({
  state,
  onOpenApp,
}: { state: OnboardingState; onOpenApp: () => void }) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center overflow-y-auto px-6 py-12">
      <section className="w-full max-w-2xl rounded-[28px] border border-zinc-200/80 bg-white p-7 shadow-[0_28px_90px_-58px_rgba(24,24,27,0.5)] sm:p-10">
        <div className="flex size-11 items-center justify-center rounded-full bg-zinc-900 text-white">
          <HugeiconsIcon icon={Tick02Icon} size={20} strokeWidth={2.2} aria-hidden />
        </div>
        <p className="mt-7 text-[11px] font-medium tracking-[0.08em] text-zinc-400">
          Setup complete
        </p>
        <h1 className="mt-2 text-[34px] font-medium leading-[1.05] tracking-[-0.05em] text-zinc-900 sm:text-[42px]">
          Vestry now has your starting picture.
        </h1>
        <p className="mt-4 max-w-xl text-[15px] leading-7 text-zinc-500">
          Your working style, goals, accounts, category system, and monthly plan are connected to
          your ledger and future conversations.
        </p>
        <div className="mt-8 grid gap-2 sm:grid-cols-2">
          {state.steps.map((step) => (
            <div
              key={step.step}
              className="flex items-center justify-between rounded-xl border border-zinc-200/80 bg-zinc-50/60 px-3.5 py-3"
            >
              <span className="text-[13px] font-medium text-zinc-700">
                {STEP_META[step.step].shortLabel}
              </span>
              <span className="text-[11px] text-zinc-400">
                {step.confirmedEntityIds.length
                  ? `${step.confirmedEntityIds.length} saved`
                  : 'Saved'}
              </span>
            </div>
          ))}
        </div>
        <Button
          type="button"
          className="mt-8 h-10 rounded-xl bg-zinc-900 px-4 text-[13px] text-white hover:bg-zinc-800"
          onClick={onOpenApp}
        >
          Open Vestry
        </Button>
      </section>
    </div>
  )
}

export function OnboardingPage() {
  const { state, pause, refresh, updateState, showCompletion } = useOnboarding()
  const navigate = useNavigate()
  const stepState = currentStepState(state)
  const [draft, setDraft] = useState<OnboardingDraft>(() => stepState?.draft ?? {})
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [chatInteractionBlocked, setChatInteractionBlocked] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const serverDraftKey = `${state.currentStep ?? 'complete'}:${stepState?.version ?? 0}`

  useEffect(() => {
    setDraft(stepState?.draft ?? {})
    setDirty(false)
    setError(null)
  }, [serverDraftKey, stepState?.draft])

  const stepNumber = state.currentStep ? ONBOARDING_STEPS.indexOf(state.currentStep) + 1 : 4
  const meta = state.currentStep ? STEP_META[state.currentStep] : null
  const canConfirm =
    Boolean(stepState?.draft) &&
    stepState?.status !== 'confirmed' &&
    !busy &&
    !chatInteractionBlocked
  const sessionId = state.sessionId

  const handleChatInteractionStateChange = useCallback(
    ({ isProcessing, hasPendingQuestion }: ChatInteractionState) => {
      setChatInteractionBlocked(isProcessing || hasPendingQuestion)
    },
    []
  )

  const saveCurrentDraft = async () => {
    if (!stepState || !state.currentStep) return state
    const nextState = await onboardingApi.saveDraft(state.currentStep, draft, stepState.version)
    const nextStep = currentStepState(nextState)
    updateState(nextState)
    setDraft(nextStep?.draft ?? draft)
    setDirty(false)
    return nextState
  }

  const syncVersionConflict = async (caught: unknown, message: string) => {
    if (!(caught instanceof UserApiError) || caught.status !== 409) return false
    const conflictState = stateFromConflict(caught)
    if (conflictState) updateState(conflictState)
    else await refresh()
    setDirty(false)
    setError(message)
    return true
  }

  const handleSave = async () => {
    if (!dirty || busy) return
    setBusy(true)
    setError(null)
    try {
      await saveCurrentDraft()
    } catch (caught) {
      if (
        !(await syncVersionConflict(
          caught,
          'This draft changed in chat. The latest version is now shown.'
        ))
      ) {
        setError(onboardingErrorMessage(caught, 'Could not save this draft.'))
      }
    } finally {
      setBusy(false)
    }
  }

  const handleConfirm = async () => {
    if (!canConfirm || !stepState || !state.currentStep) return
    setBusy(true)
    setError(null)
    try {
      const savedState = dirty ? await saveCurrentDraft() : state
      const savedStep = savedState.steps.find((candidate) => candidate.step === state.currentStep)
      const result = await onboardingApi.confirm(
        state.currentStep,
        savedStep?.version ?? stepState.version
      )
      if (result.state.status === 'completed') {
        showCompletion(result.state)
      } else {
        updateState(result.state)
      }
    } catch (caught) {
      if (
        !(await syncVersionConflict(
          caught,
          'The draft changed before confirmation. Review the latest version and try again.'
        ))
      ) {
        setError(onboardingErrorMessage(caught, 'Could not confirm this step.'))
      }
    } finally {
      setBusy(false)
    }
  }

  const stepSummary = useMemo(
    () => (stepState ? `Draft v${stepState.version}` : 'Waiting for a draft'),
    [stepState]
  )
  const budgetCategoryOptions = useMemo(() => {
    const categoriesStage = state.steps.find((candidate) => candidate.step === 'categories')
    const rows = Array.isArray(categoriesStage?.draft?.categories)
      ? categoriesStage.draft.categories
      : []
    return rows.flatMap((row) => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) return []
      const category = row as Record<string, unknown>
      if (
        category.category_type !== 'expense' ||
        category.parent_draft_id != null ||
        typeof category.entity_id !== 'string'
      ) {
        return []
      }
      return [
        {
          id: category.entity_id,
          name: typeof category.name === 'string' ? category.name : 'Expense category',
        },
      ]
    })
  }, [state.steps])

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-[#f7f7f6] text-zinc-900">
      <header className="relative z-10 shrink-0 border-b border-zinc-200/80 bg-white/95 px-4 py-3 backdrop-blur-xl sm:px-6">
        <div className="mx-auto flex w-full max-w-[1440px] items-center gap-4 lg:gap-8">
          <div className="flex shrink-0 items-center gap-2.5">
            <span className="flex size-8 items-center justify-center rounded-full border border-zinc-200 bg-white">
              <VestryLogo className="size-5" />
            </span>
            <div className="hidden sm:block">
              <p className="text-[12px] font-semibold tracking-[-0.01em] text-zinc-900">
                Personal setup
              </p>
              <p className="text-[10px] text-zinc-400">Step {stepNumber} of 4</p>
            </div>
          </div>
          <OnboardingProgress state={state} />
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-8 shrink-0 rounded-lg px-2.5 text-[12px] text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
            onClick={() => {
              pause()
              navigate('/chat')
            }}
          >
            Pause setup
          </Button>
        </div>
      </header>

      {state.status === 'completed' ? (
        <CompletionSummary state={state} onOpenApp={() => navigate('/chat')} />
      ) : !stepState || !state.currentStep || !meta || !sessionId ? (
        <div className="flex min-h-0 flex-1 items-center justify-center text-sm text-zinc-500">
          Preparing this step…
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          <section className="order-2 flex min-h-[360px] min-w-0 flex-1 flex-col overflow-hidden bg-white lg:order-1 lg:min-h-0">
            <ChatPage
              mode="onboarding"
              fixedSessionId={sessionId}
              onSessionSettled={() => {
                void refresh()
              }}
              onInteractionStateChange={handleChatInteractionStateChange}
            />
          </section>

          <aside className="order-1 flex max-h-[44vh] w-full shrink-0 flex-col overflow-hidden border-b border-zinc-200/80 bg-[#f7f7f6] lg:order-2 lg:max-h-none lg:w-[390px] lg:border-b-0 lg:border-l">
            <div className="shrink-0 px-5 pb-3 pt-5">
              <p className="text-[10px] font-medium tracking-[0.08em] text-zinc-400">
                Step {stepNumber}
              </p>
              <h1 className="mt-1 text-[22px] font-medium leading-tight tracking-[-0.04em] text-zinc-900">
                {meta.title}
              </h1>
              <p className="mt-2 text-[12px] leading-5 text-zinc-500">{meta.prompt}</p>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
              {stepState.draft ? (
                <OnboardingDraftCard
                  step={state.currentStep}
                  draft={draft}
                  disabled={busy || chatInteractionBlocked}
                  categoryOptions={budgetCategoryOptions}
                  onChange={(nextDraft) => {
                    setDraft(nextDraft)
                    setDirty(true)
                    setError(null)
                  }}
                />
              ) : (
                <section className="rounded-2xl border border-dashed border-zinc-300 bg-white/70 p-5">
                  <p className="text-[13px] font-medium text-zinc-700">No draft yet</p>
                  <p className="mt-2 text-[12px] leading-5 text-zinc-500">
                    Answer in the chat and Vestry will turn the conversation into an editable draft.
                  </p>
                </section>
              )}
            </div>
            <div className="shrink-0 border-t border-zinc-200/80 bg-white/90 px-4 py-3 backdrop-blur">
              <div className="mb-2 flex items-center justify-between gap-3">
                <span className="text-[10px] text-zinc-400">{stepSummary}</span>
                {dirty ? (
                  <span className="text-[10px] font-medium text-amber-700">Edited</span>
                ) : null}
              </div>
              {error ? (
                <p role="alert" className="mb-2 text-[11px] leading-4 text-red-600">
                  {error}
                </p>
              ) : null}
              <div className="flex items-center justify-end gap-2">
                {dirty ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-8 rounded-lg border-zinc-200 px-3 text-[12px]"
                    disabled={busy}
                    onClick={() => {
                      void handleSave()
                    }}
                  >
                    Save draft
                  </Button>
                ) : null}
                <Button
                  type="button"
                  size="sm"
                  className="h-8 rounded-lg bg-zinc-900 px-3 text-[12px] text-white hover:bg-zinc-800"
                  disabled={!canConfirm}
                  onClick={() => {
                    void handleConfirm()
                  }}
                >
                  {busy ? 'Saving…' : 'Confirm and continue'}
                </Button>
              </div>
            </div>
          </aside>
        </div>
      )}
    </div>
  )
}
