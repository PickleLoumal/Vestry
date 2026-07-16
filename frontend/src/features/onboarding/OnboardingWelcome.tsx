import { Button } from '@/components/ui/Button'
import '@fontsource-variable/shantell-sans/wght.css'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { ONBOARDING_LOCALES, detectOnboardingLocale, onboardingCopy } from './localization'
import type { OnboardingLocale } from './types'

const GREETING_INTERVAL_MS = 2400
const WELCOME_GREETINGS = ONBOARDING_LOCALES.filter(({ value }) => value !== 'zh-Hant')

function HandwrittenGreeting({ greeting, locale }: { greeting: string; locale: OnboardingLocale }) {
  const reduceMotion = useReducedMotion()
  const glyphs = [...greeting].map((character, index) => ({
    character,
    key: greeting.slice(0, index + 1),
  }))
  const useHeavierCjkWeight = locale === 'zh-Hans' || locale === 'zh-Hant' || locale === 'ja'
  const fontFamily =
    locale === 'zh-Hans'
      ? '"HanziPen SC", "Hannotate SC", "Kaiti SC", cursive'
      : locale === 'zh-Hant'
        ? '"HanziPen TC", "Hannotate TC", "BiauKai", cursive'
        : locale === 'ja'
          ? '"Klee", "YuKyokasho", "Hiragino Mincho ProN", cursive'
          : locale === 'ko'
            ? '"Nanum Pen Script", "Apple SD Gothic Neo", cursive'
            : '"Shantell Sans Variable", "Bradley Hand", cursive'

  return (
    <h1
      aria-label={greeting}
      className={`whitespace-nowrap text-[clamp(3.5rem,10vw,7.5rem)] font-normal leading-none tracking-normal text-zinc-950 ${
        locale === 'ja'
          ? '[-webkit-text-stroke:0.022em_currentColor] [paint-order:stroke_fill]'
          : ''
      }`}
      style={{ fontFamily, fontWeight: useHeavierCjkWeight ? 700 : 400 }}
    >
      {glyphs.map(({ character, key }, index) => (
        <motion.span
          key={key}
          aria-hidden="true"
          className="inline-block"
          initial={
            reduceMotion
              ? false
              : {
                  clipPath: 'inset(-18% 118% -18% -18%)',
                  opacity: 0.18,
                  y: 2,
                  rotate: -1.2,
                }
          }
          animate={{
            // Handwriting fonts commonly draw beyond their advance box. Negative insets
            // preserve those flourishes while the right edge still performs the reveal.
            clipPath: 'inset(-18% -18% -18% -18%)',
            opacity: 1,
            y: 0,
            rotate: 0,
          }}
          transition={{
            duration: reduceMotion ? 0 : 0.72,
            delay: reduceMotion ? 0 : index * 0.1,
            ease: [0.22, 1, 0.36, 1],
          }}
        >
          {character}
        </motion.span>
      ))}
    </h1>
  )
}

export function OnboardingWelcome({
  onSaveLocale,
  onFinish,
}: {
  onSaveLocale: (locale: OnboardingLocale) => Promise<void>
  onFinish: () => void
}) {
  const [scene, setScene] = useState<'greeting' | 'language' | 'introduction' | 'departing'>(
    'greeting'
  )
  const [greetingIndex, setGreetingIndex] = useState(0)
  const [locale, setLocale] = useState<OnboardingLocale>(() => detectOnboardingLocale())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const reduceMotion = useReducedMotion()
  const copy = onboardingCopy(locale)
  const activeGreeting = WELCOME_GREETINGS[greetingIndex % WELCOME_GREETINGS.length]

  useEffect(() => {
    if (scene !== 'greeting' || reduceMotion) return
    const timer = window.setInterval(() => {
      setGreetingIndex((current) => (current + 1) % WELCOME_GREETINGS.length)
    }, GREETING_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [reduceMotion, scene])

  return (
    <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-white px-6">
      <AnimatePresence
        mode="wait"
        onExitComplete={() => {
          if (scene === 'departing') onFinish()
        }}
      >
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
              <motion.div
                key={`${activeGreeting.value}-${greetingIndex}`}
                initial={{ opacity: 0, y: 6, filter: 'blur(3px)' }}
                animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                exit={{ opacity: 0, y: -6, filter: 'blur(3px)' }}
                transition={{ duration: reduceMotion ? 0 : 0.68, ease: [0.22, 1, 0.36, 1] }}
              >
                <HandwrittenGreeting
                  greeting={activeGreeting.greeting}
                  locale={activeGreeting.value}
                />
              </motion.div>
            </AnimatePresence>
            <Button
              type="button"
              variant="ghost"
              size="icon-lg"
              aria-label={onboardingCopy(detectOnboardingLocale()).start}
              className="mt-16 rounded-full font-sans text-2xl font-light text-zinc-950 hover:bg-transparent [&_span]:transition-transform [&_span]:duration-300 hover:[&_span]:translate-x-1"
              onClick={() => setScene('language')}
            >
              <span aria-hidden="true">→</span>
            </Button>
          </motion.section>
        ) : scene === 'language' ? (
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
                setLocale(selectedLocale)
                await onSaveLocale(selectedLocale)
                setScene('introduction')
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
        ) : scene === 'introduction' ? (
          <motion.section
            key="introduction"
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.985, filter: 'blur(4px)' }}
            transition={{ duration: reduceMotion ? 0 : 0.64, ease: [0.22, 1, 0.36, 1] }}
            className="flex w-full max-w-4xl flex-col items-center text-center"
          >
            <h1
              data-testid="onboarding-welcome-intro"
              className="text-balance text-[clamp(1.75rem,4vw,3.25rem)] font-medium leading-[1.45] tracking-[-0.035em] text-zinc-950"
            >
              {copy.intro}
            </h1>
            <Button
              type="button"
              variant="ghost"
              size="icon-lg"
              aria-label={copy.continue}
              className="mt-14 rounded-full font-sans text-2xl font-light text-zinc-950 hover:bg-transparent [&_span]:transition-transform [&_span]:duration-300 hover:[&_span]:translate-x-1"
              onClick={() => setScene('departing')}
            >
              <span aria-hidden="true">→</span>
            </Button>
          </motion.section>
        ) : null}
      </AnimatePresence>
    </div>
  )
}
