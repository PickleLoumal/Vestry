import ChatPage from '@/pages/ChatPage'
import { Navigation03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, animate, motion, useMotionValue } from 'framer-motion'
import { useCallback, useEffect, useState } from 'react'
import { useOnboarding } from './OnboardingGate'
import { OnboardingProfileForm, profileProgress } from './OnboardingProfileForm'
import { OnboardingWelcome } from './OnboardingWelcome'
import { onboardingApi } from './api'
import { onboardingCopy } from './localization'
import type { OnboardingLocale } from './types'

export function OnboardingPage() {
  const { state, refresh, updateState } = useOnboarding()
  const locale: OnboardingLocale = state.locale ?? 'en'
  const copy = onboardingCopy(locale)
  const progress = profileProgress(state)
  const [profileFollowPaused, setProfileFollowPaused] = useState(false)
  const [profileFollowRequestKey, setProfileFollowRequestKey] = useState(0)
  const [profilePauseRequestKey, setProfilePauseRequestKey] = useState(0)
  const formX = useMotionValue(0)
  const formY = useMotionValue(0)
  const activeVersion = state.steps.find((step) => step.step === state.currentStep)?.version ?? 0
  const profileResetKey = `${state.currentStep}:${activeVersion}:${state.profileFocus}`
  const handleProfileFollowUpdatesChange = useCallback((following: boolean) => {
    setProfileFollowPaused(!following)
  }, [])
  const resetProfileCanvas = useCallback(() => {
    const transition = { type: 'spring' as const, stiffness: 280, damping: 30, mass: 0.85 }
    animate(formX, 0, transition)
    animate(formY, 0, transition)
  }, [formX, formY])

  useEffect(() => {
    if (profileResetKey) resetProfileCanvas()
  }, [profileResetKey, resetProfileCanvas])

  if (!state.welcomeCompleted) {
    return (
      <OnboardingWelcome
        onComplete={async (selectedLocale) => {
          updateState(await onboardingApi.saveWelcome(selectedLocale))
        }}
      />
    )
  }

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key="onboarding-chat"
        initial={{ opacity: 0, scale: 0.995 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
        className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-zinc-100 text-zinc-900"
      >
        {state.sessionId ? (
          <main
            data-onboarding-layout="form-canvas-floating-chat"
            className="relative isolate flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-zinc-100"
          >
            <section
              data-testid="onboarding-profile-region"
              aria-label={copy.formTitle}
              className="absolute inset-0 hidden items-center justify-center bg-zinc-100 px-8 py-6 lg:flex xl:px-12 xl:py-8"
            >
              <div
                aria-hidden
                data-testid="onboarding-dot-grid"
                className="pointer-events-none absolute inset-0 overflow-hidden"
              >
                <div
                  data-testid="onboarding-dot-grid-primary"
                  className="absolute bottom-0 left-0 h-[76%] w-[72%] bg-[radial-gradient(circle,rgba(82,82,91,0.3)_1px,transparent_1.2px)] [background-position:20px_20px] [background-size:40px_40px] [mask-image:radial-gradient(ellipse_at_34%_62%,black_0%,black_48%,transparent_88%)] [-webkit-mask-image:radial-gradient(ellipse_at_34%_62%,black_0%,black_48%,transparent_88%)]"
                />
                <div
                  data-testid="onboarding-dot-grid-boundary"
                  className="absolute bottom-[8%] left-[57%] h-[54%] w-[24%] bg-[radial-gradient(circle,rgba(82,82,91,0.22)_0.55px,transparent_0.8px)] [background-position:20px_20px] [background-size:40px_40px] [mask-image:radial-gradient(ellipse_at_left_center,black_0%,transparent_78%)] [-webkit-mask-image:radial-gradient(ellipse_at_left_center,black_0%,transparent_78%)]"
                />
              </div>
              <motion.div
                data-testid="onboarding-draggable-form"
                drag
                dragConstraints={{ left: -280, right: 280, top: -180, bottom: 180 }}
                dragElastic={0.06}
                dragMomentum={false}
                style={{ x: formX, y: formY }}
                whileDrag={{ scale: 0.997 }}
                onDragStart={() => setProfilePauseRequestKey((current) => current + 1)}
                className="relative z-10 h-full w-full max-w-[82rem] cursor-grab touch-none overflow-hidden rounded-[24px] bg-white shadow-[0_1px_0_rgba(0,0,0,0.025)] active:cursor-grabbing"
              >
                <OnboardingProfileForm
                  state={state}
                  locale={locale}
                  showCurrentControl={false}
                  followUpdatesRequestKey={profileFollowRequestKey}
                  pauseFollowRequestKey={profilePauseRequestKey}
                  onFollowUpdatesChange={handleProfileFollowUpdatesChange}
                />
              </motion.div>
            </section>
            <details className="group max-h-[55vh] shrink-0 bg-white lg:hidden">
              <summary className="flex h-11 cursor-pointer list-none items-center justify-between px-4 text-xs font-medium text-zinc-700">
                <span>{copy.formTitle}</span>
                <span className="text-zinc-400">{progress}%</span>
              </summary>
              <div className="h-[min(28rem,48vh)]">
                <OnboardingProfileForm
                  state={state}
                  locale={locale}
                  showCurrentControl={false}
                  followUpdatesRequestKey={profileFollowRequestKey}
                  onFollowUpdatesChange={handleProfileFollowUpdatesChange}
                />
              </div>
            </details>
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
                onboardingIntro={copy.intro}
                composerPlaceholder=""
                composerAccessory={
                  profileFollowPaused ? (
                    <button
                      type="button"
                      className="relative inline-flex h-8 items-center justify-center gap-1.5 rounded-full bg-white px-3 text-[11px] text-zinc-600 shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)] transition-[box-shadow,transform] duration-150 ease-out after:absolute after:left-1/2 after:top-1/2 after:h-10 after:w-full after:min-w-10 after:-translate-x-1/2 after:-translate-y-1/2 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_1px_2px_-1px_rgba(0,0,0,0.08),0_2px_4px_0_rgba(0,0,0,0.06)] active:scale-[0.96]"
                      onClick={() => {
                        setProfileFollowRequestKey((current) => current + 1)
                        resetProfileCanvas()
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
