import ChatPage from '@/pages/ChatPage'
import { Navigation03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useCallback, useState } from 'react'
import { OnboardingCompletion } from './OnboardingCompletion'
import { useOnboarding } from './OnboardingGate'
import { OnboardingProfileForm, profileProgress } from './OnboardingProfileForm'
import { OnboardingWelcome } from './OnboardingWelcome'
import { onboardingApi } from './api'
import { onboardingCopy } from './localization'
import type { OnboardingLocale, OnboardingState } from './types'

export {
  calculateProfileCanvasDragConstraints,
  calculateProfileCanvasFocusTranslation,
  calculateProfileCanvasLogoTranslation,
} from './OnboardingProfileForm'

type ProfileEntrancePhase = 'waiting' | 'logo' | 'form' | 'complete'

function hasStartedOnboardingProfile(state: OnboardingState): boolean {
  return (
    (state.formProgress?.completed ?? 0) > 0 ||
    state.steps.some((step) => step.status === 'reviewed' || step.status === 'confirmed') ||
    (state.currentStep !== null && state.currentStep !== 'baseline') ||
    Object.values(state.sectionCompletion).some((completion) => completion > 0)
  )
}

export function OnboardingPage() {
  const { state, refresh, updateState } = useOnboarding()
  const locale: OnboardingLocale = state.locale ?? 'en'
  const copy = onboardingCopy(locale)
  const progress = profileProgress(state)
  const [profileFollowPaused, setProfileFollowPaused] = useState(false)
  const [profileFollowRequestKey, setProfileFollowRequestKey] = useState(0)
  const [welcomeFlowActive, setWelcomeFlowActive] = useState(() => !state.welcomeCompleted)
  const [profileEntrancePhase, setProfileEntrancePhase] = useState<ProfileEntrancePhase>(() =>
    state.welcomeCompleted ? 'complete' : 'waiting'
  )
  const reduceMotion = useReducedMotion()
  const profileEntranceActive = profileEntrancePhase === 'logo' || profileEntrancePhase === 'form'
  const showOnboardingGuide = !hasStartedOnboardingProfile(state)
  const handleProfileFollowUpdatesChange = useCallback((following: boolean) => {
    setProfileFollowPaused(!following)
  }, [])
  const handleProfileEntranceReveal = useCallback(() => {
    setProfileEntrancePhase('form')
  }, [])
  const handleProfileEntranceComplete = useCallback(() => {
    setProfileEntrancePhase('complete')
  }, [])

  if (welcomeFlowActive) {
    return (
      <OnboardingWelcome
        onSaveLocale={async (selectedLocale) => {
          updateState(await onboardingApi.saveWelcome(selectedLocale))
        }}
        onFinish={() => {
          setProfileEntrancePhase('logo')
          setWelcomeFlowActive(false)
        }}
      />
    )
  }

  if (state.status === 'completed') {
    return <OnboardingCompletion state={state} locale={locale} />
  }

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key="onboarding-chat"
        data-onboarding-entrance={profileEntrancePhase}
        initial={profileEntrancePhase === 'complete' ? { opacity: 0, scale: 0.995 } : false}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: reduceMotion ? 0 : 0.72, ease: [0.22, 1, 0.36, 1] }}
        className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-zinc-100 text-zinc-900"
      >
        {state.sessionId ? (
          <main
            data-onboarding-layout="form-canvas-floating-chat"
            className="relative isolate flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-zinc-100"
          >
            <motion.section
              data-onboarding-profile-region
              data-testid="onboarding-profile-region"
              aria-label={copy.formTitle}
              className="absolute inset-0 hidden items-center justify-center bg-zinc-100 px-8 py-6 lg:flex xl:px-12 xl:py-8"
            >
              <motion.div
                aria-hidden
                data-testid="onboarding-entry-wash"
                className="pointer-events-none absolute inset-0 z-0 bg-white"
                initial={{ opacity: profileEntranceActive ? 1 : 0 }}
                animate={{ opacity: profileEntrancePhase === 'logo' ? 1 : 0 }}
                transition={{
                  duration: reduceMotion ? 0 : 0.82,
                  ease: [0.22, 1, 0.36, 1],
                }}
              />
              <motion.div
                aria-hidden
                data-testid="onboarding-dot-grid"
                initial={profileEntranceActive ? { opacity: 0 } : false}
                animate={{ opacity: profileEntrancePhase === 'logo' ? 0 : 1 }}
                transition={{
                  duration: reduceMotion ? 0 : 0.9,
                  delay: profileEntrancePhase === 'form' ? 0.12 : 0,
                  ease: [0.22, 1, 0.36, 1],
                }}
                className="pointer-events-none absolute inset-0 z-[1] overflow-hidden"
              >
                <div
                  data-testid="onboarding-dot-grid-primary"
                  className="absolute bottom-0 left-0 h-[76%] w-[72%] bg-[radial-gradient(circle,rgba(82,82,91,0.3)_1px,transparent_1.2px)] [background-position:20px_20px] [background-size:40px_40px] [mask-image:radial-gradient(ellipse_at_34%_62%,black_0%,black_68%,transparent_92%)] [-webkit-mask-image:radial-gradient(ellipse_at_34%_62%,black_0%,black_68%,transparent_92%)]"
                />
                <div
                  data-testid="onboarding-dot-grid-boundary"
                  className="absolute bottom-[8%] left-[57%] h-[54%] w-[24%] bg-[radial-gradient(circle,rgba(82,82,91,0.22)_0.55px,transparent_0.8px)] [background-position:20px_20px] [background-size:40px_40px] [mask-image:radial-gradient(ellipse_at_left_center,black_0%,black_56%,transparent_88%)] [-webkit-mask-image:radial-gradient(ellipse_at_left_center,black_0%,black_56%,transparent_88%)]"
                />
              </motion.div>
              <OnboardingProfileForm
                state={state}
                locale={locale}
                followUpdatesRequestKey={profileFollowRequestKey}
                onFollowUpdatesChange={handleProfileFollowUpdatesChange}
                draggableCanvas
                entranceActive={profileEntranceActive}
                onEntranceReveal={handleProfileEntranceReveal}
                onEntranceComplete={handleProfileEntranceComplete}
              />
            </motion.section>
            {profileEntrancePhase === 'complete' ? (
              <details className="group max-h-[55vh] shrink-0 bg-white lg:hidden">
                <summary className="flex h-11 cursor-pointer list-none items-center justify-between px-4 text-xs font-medium text-zinc-700">
                  <span>{copy.formTitle}</span>
                  <span className="text-zinc-400">{progress}%</span>
                </summary>
                <div className="h-[min(28rem,48vh)]">
                  <OnboardingProfileForm
                    state={state}
                    locale={locale}
                    followUpdatesRequestKey={profileFollowRequestKey}
                    onFollowUpdatesChange={handleProfileFollowUpdatesChange}
                  />
                </div>
              </details>
            ) : null}
            <AnimatePresence>
              {profileEntrancePhase === 'complete' ? (
                <motion.aside
                  data-testid="onboarding-chat-overlay"
                  initial={{ opacity: 0, x: 56 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ duration: 0.65, delay: 0.08, ease: [0.22, 1, 0.36, 1] }}
                  className="relative min-h-0 min-w-0 flex-1 bg-transparent lg:absolute lg:inset-y-0 lg:right-0 lg:z-30 lg:w-[clamp(28rem,38vw,42rem)] lg:flex-none"
                >
                  <div
                    aria-hidden
                    data-testid="onboarding-chat-boundary"
                    className="pointer-events-none absolute inset-y-0 -left-[18rem] right-0 hidden bg-[#F4F4F5] [mask-image:linear-gradient(to_right,transparent_0,black_18rem,black_100%)] [-webkit-mask-image:linear-gradient(to_right,transparent_0,black_18rem,black_100%)] lg:block"
                  />
                  <ChatPage
                    mode="onboarding"
                    fixedSessionId={state.sessionId}
                    onboardingIntro={showOnboardingGuide ? copy.chatGuide : null}
                    composerPlaceholder={copy.placeholder}
                    composerAccessory={
                      profileFollowPaused ? (
                        <button
                          type="button"
                          className="relative inline-flex h-8 items-center justify-center gap-1.5 rounded-full bg-white px-3 text-[11px] text-zinc-600 shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)] transition-[box-shadow,transform] duration-150 ease-out after:absolute after:left-1/2 after:top-1/2 after:h-10 after:w-full after:min-w-10 after:-translate-x-1/2 after:-translate-y-1/2 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_0_rgba(0,0,0,0.06)] active:scale-[0.96]"
                          onClick={() => {
                            setProfileFollowRequestKey((current) => current + 1)
                          }}
                        >
                          <HugeiconsIcon
                            icon={Navigation03Icon}
                            size={13}
                            strokeWidth={1.8}
                            aria-hidden
                          />
                          {copy.current}
                        </button>
                      ) : null
                    }
                    onOnboardingDraftUpdated={() => {
                      void refresh()
                    }}
                    onSessionSettled={() => {
                      void refresh()
                    }}
                  />
                </motion.aside>
              ) : null}
            </AnimatePresence>
          </main>
        ) : (
          <div className="flex min-h-0 flex-1 items-center justify-center text-sm text-zinc-500">
            {copy.preparing}
          </div>
        )}
      </motion.div>
    </AnimatePresence>
  )
}
