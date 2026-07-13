import { Button } from '@/components/ui/Button'
import { AnimatePresence, motion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { ONBOARDING_LOCALES, detectOnboardingLocale, onboardingCopy } from './localization'
import type { OnboardingLocale } from './types'

export function OnboardingWelcome({
  onComplete,
}: {
  onComplete: (locale: OnboardingLocale) => Promise<void>
}) {
  const [scene, setScene] = useState<'greeting' | 'language'>('greeting')
  const [greetingIndex, setGreetingIndex] = useState(0)
  const [locale, setLocale] = useState<OnboardingLocale>(() => detectOnboardingLocale())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const copy = onboardingCopy(locale)

  useEffect(() => {
    if (scene !== 'greeting') return
    const timer = window.setInterval(() => {
      setGreetingIndex((current) => (current + 1) % ONBOARDING_LOCALES.length)
    }, 1100)
    return () => window.clearInterval(timer)
  }, [scene])

  return (
    <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-white px-6">
      <AnimatePresence mode="wait">
        {scene === 'greeting' ? (
          <motion.section
            key="greeting"
            initial={{ opacity: 0, scale: 0.985 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 1.015 }}
            transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
            className="flex min-h-[22rem] w-full max-w-xl flex-col items-center justify-center text-center"
          >
            <AnimatePresence mode="wait">
              <motion.h1
                key={`${ONBOARDING_LOCALES[greetingIndex].value}-${greetingIndex}`}
                initial={{ opacity: 0, y: 8, filter: 'blur(6px)' }}
                animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                exit={{ opacity: 0, y: -8, filter: 'blur(6px)' }}
                transition={{ duration: 0.42 }}
                className="text-[clamp(3.5rem,10vw,7.5rem)] font-medium leading-none tracking-[-0.075em] text-zinc-950"
              >
                {ONBOARDING_LOCALES[greetingIndex].greeting}
              </motion.h1>
            </AnimatePresence>
            <Button
              type="button"
              className="mt-16 h-11 rounded-full px-7 text-sm"
              onClick={() => setScene('language')}
            >
              {onboardingCopy(detectOnboardingLocale()).start}
            </Button>
          </motion.section>
        ) : (
          <motion.form
            key="language"
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -12 }}
            transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
            className="w-full max-w-sm"
            onSubmit={async (event) => {
              event.preventDefault()
              const selected = new FormData(event.currentTarget).get('locale')
              const selectedLocale = ONBOARDING_LOCALES.some((item) => item.value === selected)
                ? (selected as OnboardingLocale)
                : locale
              setBusy(true)
              setError(false)
              try {
                await onComplete(selectedLocale)
              } catch {
                setError(true)
              } finally {
                setBusy(false)
              }
            }}
          >
            <h1 className="text-center text-3xl font-medium tracking-[-0.045em] text-zinc-950">
              {copy.chooseLanguage}
            </h1>
            <label
              className="mt-10 block text-xs font-medium text-zinc-500"
              htmlFor="onboarding-language"
            >
              {copy.language}
            </label>
            <select
              id="onboarding-language"
              name="locale"
              aria-label="Language"
              value={locale}
              onChange={(event) => {
                setError(false)
                setLocale(event.target.value as OnboardingLocale)
              }}
              className="mt-2 h-12 w-full appearance-none rounded-2xl border border-zinc-200 bg-white px-4 text-[15px] text-zinc-900 outline-none transition-shadow focus:ring-4 focus:ring-zinc-100"
            >
              {ONBOARDING_LOCALES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <Button type="submit" disabled={busy} className="mt-5 h-12 w-full rounded-2xl text-sm">
              {copy.continue}
            </Button>
            {error ? (
              <p className="mt-3 text-center text-xs text-red-600" role="alert">
                {copy.continueError}
              </p>
            ) : null}
          </motion.form>
        )}
      </AnimatePresence>
    </div>
  )
}
