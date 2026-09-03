import { Button } from '@/components/ui/Button'
import '@fontsource-variable/shantell-sans/wght.css'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useEffect, useState } from 'react'

const GREETING_INTERVAL_MS = 2400
export const ONBOARDING_COMPLETION_GREETINGS = [
  { key: 'en', text: 'Hello', fontFamily: '"Shantell Sans Variable", "Bradley Hand", cursive' },
  { key: 'zh-Hans', text: '你好', fontFamily: '"HanziPen SC", "Hannotate SC", cursive' },
  { key: 'es', text: 'Hola', fontFamily: '"Shantell Sans Variable", "Bradley Hand", cursive' },
  { key: 'fr', text: 'Bonjour', fontFamily: '"Shantell Sans Variable", "Bradley Hand", cursive' },
  { key: 'ja', text: 'こんにちは', fontFamily: '"Klee", "YuKyokasho", cursive' },
  { key: 'ko', text: '안녕하세요', fontFamily: '"Nanum Pen Script", cursive' },
] as const

function HandwrittenGreeting({
  greeting,
}: {
  greeting: (typeof ONBOARDING_COMPLETION_GREETINGS)[number]
}) {
  const reduceMotion = useReducedMotion()

  return (
    <h1
      aria-label={greeting.text}
      className="whitespace-nowrap text-[clamp(3.5rem,10vw,7.5rem)] font-normal leading-none tracking-normal text-zinc-950"
      style={{ fontFamily: greeting.fontFamily }}
    >
      {[...greeting.text].map((character, index) => (
        <motion.span
          key={`${greeting.key}-${index}`}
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

export function OnboardingCompletionWelcome({ onEnter }: { onEnter: () => void }) {
  const [greetingIndex, setGreetingIndex] = useState(0)
  const reduceMotion = useReducedMotion()
  const greeting =
    ONBOARDING_COMPLETION_GREETINGS[greetingIndex % ONBOARDING_COMPLETION_GREETINGS.length]

  useEffect(() => {
    if (reduceMotion) return
    const timer = window.setInterval(() => {
      setGreetingIndex((current) => (current + 1) % ONBOARDING_COMPLETION_GREETINGS.length)
    }, GREETING_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [reduceMotion])

  return (
    <section className="flex min-h-[22rem] w-full flex-col items-center justify-center text-center">
      <AnimatePresence mode="wait">
        <motion.div
          key={`${greeting.key}-${greetingIndex}`}
          initial={reduceMotion ? false : { opacity: 0, y: 6, filter: 'blur(3px)' }}
          animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
          exit={reduceMotion ? undefined : { opacity: 0, y: -6, filter: 'blur(3px)' }}
          transition={{ duration: reduceMotion ? 0 : 0.68, ease: [0.22, 1, 0.36, 1] }}
        >
          <HandwrittenGreeting greeting={greeting} />
        </motion.div>
      </AnimatePresence>
      <Button
        type="button"
        variant="ghost"
        size="icon-lg"
        aria-label="Enter Vestry"
        className="mt-16 rounded-full font-sans text-2xl font-light text-zinc-950 hover:bg-transparent [&_span]:transition-transform [&_span]:duration-300 hover:[&_span]:translate-x-1"
        onClick={onEnter}
      >
        <span aria-hidden="true">→</span>
      </Button>
    </section>
  )
}
