import heroBackgroundUrl from '@/assets/landing/hero-background.jpg'
import { cn } from '@/lib/utils'
import type { AnalysisPart, FactRow, VerifiedClaim } from '@/shared/api/streaming'
import { ArrowUp01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'
import { VestryLogo } from '../brand/VestryLogo'
import { StructuredDocumentRenderer } from '../widgets'
import { ParticleRing } from './ParticleRing'
import {
  DEMO_CASH_FACTS,
  DEMO_CASH_MARKDOWN,
  DEMO_CASH_QUESTION,
  DEMO_CASH_VERIFICATIONS,
  DEMO_CHECKUP_FACTS,
  DEMO_CHECKUP_MARKDOWN,
  DEMO_CHECKUP_VERIFICATIONS,
  DEMO_TOKYO_FACTS,
  DEMO_TOKYO_MARKDOWN,
  DEMO_TOKYO_QUESTION,
  DEMO_TOKYO_VERIFICATIONS,
} from './mockData'
import { ScrollReveal } from './motion'

/** Set false to hide the hero answer triptych while iterating on layout. */
const SHOW_HERO_ANSWER_TRIPTYCH = false
/** Set false to hide the particle ring while iterating on layout. */
const SHOW_HERO_PARTICLE_RING = false

/** Each answer's markdown, wrapped as a single text part for the chat renderer. */
const CHECKUP_PARTS: AnalysisPart[] = [{ type: 'text', text: DEMO_CHECKUP_MARKDOWN }]
const TOKYO_PARTS: AnalysisPart[] = [{ type: 'text', text: DEMO_TOKYO_MARKDOWN }]
const CASH_PARTS: AnalysisPart[] = [{ type: 'text', text: DEMO_CASH_MARKDOWN }]

/**
 * Local typographic scale-down for the answer. `StructuredDocumentRenderer` is
 * the shared chat surface (16px / leading-7); on the landing hero we want it
 * denser, so these descendant overrides shrink the font and tighten the line
 * and block spacing without touching the production component.
 */
const COMPACT_ANSWER_TYPOGRAPHY = [
  '[&>div]:!text-[13.5px] [&>div]:!leading-[1.5]',
  '[&_p]:!text-[13.5px] [&_p]:!leading-[1.5] [&_p]:!mb-2.5',
  '[&_li]:!text-[13.5px] [&_li]:!leading-[1.5]',
  '[&_ul]:!my-2.5 [&_ol]:!my-2.5 [&_ul]:!space-y-1.5 [&_ol]:!space-y-1.5',
  '[&_h1]:!text-[19px] [&_h1]:!mb-3',
  '[&_h2]:!text-[15px] [&_h2]:!mt-5 [&_h2]:!mb-2',
  '[&_h3]:!text-[13.5px] [&_h3]:!mt-4 [&_h3]:!mb-2',
  '[&_table]:!my-3 [&_td]:!py-1.5 [&_td]:!text-[13px] [&_th]:!py-1.5',
].join(' ')

/** Questions that cycle through the hero prompt box, typed character by character. */
const HERO_PROMPTS = [
  'How have tariffs impacted my portfolio?',
  'Can I afford a two-week trip to Tokyo?',
  'Am I on track to retire by 55?',
  'Where is my money leaking each month?',
  'Should I pay off my mortgage faster?',
  'Is now a good time to rebalance?',
] as const

/**
 * A non-interactive search bar that endlessly types finance questions, pauses,
 * deletes, then moves to the next — implying the breadth of what Vestry answers.
 * Purely decorative: clicking it routes to the access form like the CTA.
 */
function TypingPrompt() {
  const [text, setText] = useState('')

  useEffect(() => {
    // All loop state lives in this closure so each StrictMode mount is fully
    // isolated; `cancelled` + a single tracked timeout guarantee cleanup stops
    // the chain. setText is called with a plain value (pure) — scheduling never
    // happens inside a state updater, so StrictMode cannot fan out timers.
    let timeout: ReturnType<typeof setTimeout>
    let cancelled = false
    let index = 0
    let len = 0
    let phase: 'typing' | 'pausing' | 'deleting' = 'typing'

    const schedule = (ms: number) => {
      if (cancelled) return
      timeout = setTimeout(tick, ms)
    }

    const stepTyping = (full: string) => {
      len += 1
      setText(full.slice(0, len))
      if (len >= full.length) {
        phase = 'pausing'
        schedule(1000)
      } else {
        schedule(38 + Math.random() * 42)
      }
    }

    const stepDeleting = (full: string) => {
      len -= 1
      setText(full.slice(0, len))
      if (len > 0) {
        schedule(24 + Math.random() * 22)
        return
      }
      phase = 'typing'
      index = (index + 1) % HERO_PROMPTS.length
      schedule(500)
    }

    const tick = () => {
      if (cancelled) return
      const full = HERO_PROMPTS[index]
      if (phase === 'pausing') {
        phase = 'deleting'
        schedule(600)
      } else if (phase === 'typing') {
        stepTyping(full)
      } else {
        stepDeleting(full)
      }
    }

    schedule(600)
    return () => {
      cancelled = true
      clearTimeout(timeout)
    }
  }, [])

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none mx-auto flex w-full max-w-[560px] select-none items-center gap-3 rounded-full border border-white/15 bg-white/10 py-3 pl-6 pr-2.5 text-left shadow-[0_18px_55px_rgba(0,0,0,0.28)] backdrop-blur-md"
    >
      <span className="min-w-0 flex-1 truncate text-[15px] leading-none tracking-[-0.01em] text-white/90 md:text-[16px]">
        {text}
        <span className="ml-0.5 inline-block h-[1em] w-px -translate-y-[0.06em] animate-pulse bg-white/80 align-middle" />
      </span>
      <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-white/20 text-white">
        <HugeiconsIcon icon={ArrowUp01Icon} size={20} strokeWidth={2.25} aria-hidden />
      </span>
    </div>
  )
}

interface AnswerCardProps {
  question: string
  parts: AnalysisPart[]
  facts: FactRow[]
  verifiedClaims: VerifiedClaim[]
  /** Horizontal padding scale; the centre card is roomier than the flanks. */
  roomy?: boolean
  /** Question-bubble alignment. Chat default is right; flanks may pin left. */
  questionAlign?: 'left' | 'right'
}

/**
 * One chat answer rendered as the production surface: a right-aligned question
 * bubble above the strategist's reply with inline, hoverable fact citations.
 * Used three times in the hero — once at centre, twice as shorter flanks.
 */
function AnswerCard({
  question,
  parts,
  facts,
  verifiedClaims,
  roomy = false,
  questionAlign = 'right',
}: AnswerCardProps) {
  return (
    <div
      className={`h-full overflow-hidden rounded-t-[24px] bg-white pt-7 ring-1 ring-zinc-900/[0.06] shadow-[0_1px_2px_rgba(0,0,0,0.04),0_30px_70px_-42px_rgba(0,0,0,0.3)] ${
        roomy ? 'px-6 md:px-14 md:pt-10' : 'px-6 md:px-8'
      }`}
    >
      <div className={`flex ${questionAlign === 'left' ? 'justify-start' : 'justify-end'}`}>
        <div className="w-fit max-w-[88%] rounded-2xl bg-zinc-50 px-4 py-2.5 text-left text-[14px] font-normal leading-relaxed text-zinc-900 md:text-[15px]">
          {question}
        </div>
      </div>

      <div className={`mt-6 ${COMPACT_ANSWER_TYPOGRAPHY}`}>
        <StructuredDocumentRenderer
          parts={parts}
          facts={facts}
          verifiedClaims={verifiedClaims}
          factHoverScale={0.9}
        />
      </div>
    </div>
  )
}

/**
 * Hero. A single viewport: a compact headline on the tinted particle field,
 * with a triptych of real chat answers rising from the lower half as the hero
 * visual. The centre card is the full financial check-up; two shorter flanks —
 * a Tokyo affordability call and an idle-cash deployment plan — sit a touch
 * lower and tuck their inner edges behind the centre, implying a whole library
 * of verified answers. The flanks appear only at `lg` and up; below that the
 * centre card stands alone so the answer stays readable. All feet dissolve into
 * a shared gradient so the hero never exceeds one screen.
 */
export function HeroSection() {
  return (
    <section
      data-landing-nav-theme="dark"
      className="relative flex h-svh min-h-[680px] flex-col overflow-hidden bg-zinc-950"
    >
      <img
        src={heroBackgroundUrl}
        alt=""
        className="pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover object-[58%_center] md:object-center"
        draggable={false}
      />
      <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(90deg,rgba(0,0,0,0.50)_0%,rgba(0,0,0,0.34)_44%,rgba(0,0,0,0.42)_100%)]" />
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-56 bg-gradient-to-b from-transparent to-black" />

      {SHOW_HERO_PARTICLE_RING ? (
        <ParticleRing className="pointer-events-none absolute inset-0 h-full w-full opacity-50" />
      ) : null}

      {/* Top: the promise. When the answer triptych is hidden, this is the
          whole hero composition, so centre it in the hero instead of keeping
          the card-pinned offset used by the triptych layout. */}
      <div
        className={cn(
          'relative z-30 px-6 text-center md:px-12',
          SHOW_HERO_ANSWER_TRIPTYCH
            ? 'shrink-0 pt-16 md:pt-24'
            : 'flex min-h-0 flex-1 items-center justify-center'
        )}
      >
        <div
          className={cn(
            'mx-auto w-full max-w-[860px]',
            SHOW_HERO_ANSWER_TRIPTYCH && 'translate-y-16 md:translate-y-24'
          )}
        >
          <ScrollReveal y={24}>
            <p className="mb-4 font-sans text-[12px] font-medium text-white/72 md:mb-5 md:text-[13px]">
              AI for finance
            </p>
            <h1 className="font-serif whitespace-nowrap text-[44px] font-normal leading-[1.02] tracking-[-0.01em] text-white drop-shadow-[0_2px_24px_rgba(0,0,0,0.35)] md:text-[72px]">
              Stop guessing with your finances.
            </h1>
          </ScrollReveal>

          <ScrollReveal y={24} delay={0.08}>
            <p className="mx-auto mt-5 flex max-w-[52ch] items-center justify-center gap-2 text-balance text-[15px] leading-[1.5] tracking-[-0.01em] text-white/[0.78] drop-shadow-[0_1px_18px_rgba(0,0,0,0.35)] md:text-[17px]">
              <span>Ask</span>
              <span className="inline-flex items-center">
                <VestryLogo
                  className="size-8 shrink-0"
                  imageClassName="brightness-0 invert opacity-[0.85]"
                />
                <span>Vestry</span>
              </span>
              <span>before next move.</span>
            </p>
          </ScrollReveal>

          <ScrollReveal y={24} delay={0.16}>
            <div className="mt-7 flex justify-center">
              <a
                href="#access"
                className="relative z-10 flex items-center justify-center rounded-md bg-white px-5 py-3 text-center text-[15px] font-medium leading-none tracking-[-0.01em] text-zinc-950 shadow-[0_18px_55px_rgba(0,0,0,0.28)] transition-colors duration-300 hover:bg-zinc-200 focus:bg-zinc-200 focus:outline-none"
              >
                Request access
              </a>
            </div>
          </ScrollReveal>

          <ScrollReveal y={24} delay={0.24}>
            <div className="mt-7">
              <TypingPrompt />
            </div>
          </ScrollReveal>
        </div>
      </div>

      {SHOW_HERO_ANSWER_TRIPTYCH ? (
        <div className="relative z-10 mt-8 min-h-0 flex-1 md:mt-10">
          {/* Shared centred track: all three cards size to the same box; the
              flanks are pulled outward by a translate so an identical-width card
              peeks on each side and dissolves behind the centre via a mask. */}
          <div className="relative mx-auto h-full w-full max-w-[1080px] origin-bottom scale-90 px-6 md:px-12">
            {/* Left flank — Tokyo affordability. Same width as centre, shifted out
                so only its outer edge peeks. The card dissolves at its inner edge
                via a mask, but sits on an opaque white plate so the fade reveals
                white — never the particle field behind. lg+ only. */}
            <ScrollReveal
              x={-48}
              delay={0.42}
              className="absolute inset-x-6 top-[60px] bottom-0 z-0 hidden -translate-x-[62%] opacity-70 md:inset-x-12 lg:block"
            >
              <div className="relative h-full">
                <div className="absolute inset-0 rounded-t-[24px] bg-white" />
                <div className="relative h-full [mask-image:linear-gradient(to_right,#000_0%,#000_42%,transparent_72%)] [-webkit-mask-image:linear-gradient(to_right,#000_0%,#000_42%,transparent_72%)]">
                  <AnswerCard
                    question={DEMO_TOKYO_QUESTION}
                    parts={TOKYO_PARTS}
                    facts={DEMO_TOKYO_FACTS}
                    verifiedClaims={DEMO_TOKYO_VERIFICATIONS}
                    roomy
                    questionAlign="left"
                  />
                </div>
              </div>
            </ScrollReveal>

            {/* Right flank — idle-cash deployment. Mirror of the left flank. */}
            <ScrollReveal
              x={48}
              delay={0.42}
              className="absolute inset-x-6 top-[60px] bottom-0 z-0 hidden translate-x-[62%] opacity-70 md:inset-x-12 lg:block"
            >
              <div className="relative h-full">
                <div className="absolute inset-0 rounded-t-[24px] bg-white" />
                <div className="relative h-full [mask-image:linear-gradient(to_left,#000_0%,#000_42%,transparent_72%)] [-webkit-mask-image:linear-gradient(to_left,#000_0%,#000_42%,transparent_72%)]">
                  <AnswerCard
                    question={DEMO_CASH_QUESTION}
                    parts={CASH_PARTS}
                    facts={DEMO_CASH_FACTS}
                    verifiedClaims={DEMO_CASH_VERIFICATIONS}
                    roomy
                  />
                </div>
              </div>
            </ScrollReveal>

            {/* Centre — full financial check-up, tallest, above the flanks. */}
            <ScrollReveal y={32} delay={0.3} className="relative z-10 h-full">
              <AnswerCard
                question="Give me a full read on my finances — am I actually on track?"
                parts={CHECKUP_PARTS}
                facts={DEMO_CHECKUP_FACTS}
                verifiedClaims={DEMO_CHECKUP_VERIFICATIONS}
                roomy
              />
            </ScrollReveal>
          </div>

          {/* Fade every card's foot into the page — part of the hero visual */}
          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 h-44 bg-gradient-to-b from-transparent via-white/80 to-white" />
        </div>
      ) : null}
    </section>
  )
}
