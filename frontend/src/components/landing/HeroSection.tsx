import heroBackgroundUrl from '@/assets/landing/hero-background.jpg'
import heroBackgroundVideoUrl from '@/assets/landing/hero-background.mp4'
import type { AnalysisPart, FactRow, VerifiedClaim } from '@/shared/api/streaming'
import { gsap } from 'gsap'
import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import { ArrowUp01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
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
  'How will exercising my ISOs affect my AMT liability this year?',
  'What is my consolidated net worth across USD, HKD, and SGD?',
  'How much cash do I have left to spend this week?',
  'How much cash do I need to reserve for my upcoming RSU vesting?',
  'What is my actual cash runway right now?',
  'Can my HKD cash flow safely cover my USD mortgage next quarter?',
  'How much did I lose to foreign exchange fees last quarter?',
  'What is my total asset allocation across my personal and holding entities?',
] as const

const STATEMENT_DOT_COLUMNS: {
  id: string
  dots: { id: string; mobileOnly?: boolean }[]
}[] = [
  {
    id: 'outer-left',
    dots: [
      { id: 'top' },
      { id: 'middle' },
      { id: 'bottom' },
      { id: 'mobile-bottom', mobileOnly: true },
    ],
  },
  { id: 'inner-left', dots: [{ id: 'top' }, { id: 'middle' }, { id: 'bottom' }] },
  { id: 'center', dots: [{ id: 'top' }, { id: 'bottom' }] },
  { id: 'inner-right', dots: [{ id: 'top' }, { id: 'middle' }, { id: 'bottom' }] },
  {
    id: 'outer-right',
    dots: [
      { id: 'top' },
      { id: 'middle' },
      { id: 'bottom' },
      { id: 'mobile-bottom', mobileOnly: true },
    ],
  },
] as const

const STATEMENT_LINES = [
  ['Bridging', 'generative', 'AI'],
  ['with', 'your', 'living', 'financial', 'context.'],
] as const

/**
 * A non-interactive search bar that endlessly types finance questions, pauses,
 * deletes, then moves to the next — implying the breadth of what Vestry answers.
 * Purely decorative.
 */
function TypingPrompt() {
  const [text, setText] = useState('')

  useEffect(() => {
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
      className="pointer-events-none flex w-full select-none items-center gap-3 rounded-full border border-white/15 bg-white/10 py-2 pl-5 pr-2 text-left shadow-[0_18px_55px_rgba(0,0,0,0.28)] backdrop-blur-md"
    >
      <span className="min-w-0 flex-1 truncate text-[15px] leading-none tracking-[-0.01em] text-white/90 md:text-[16px]">
        {text}
        <span className="ml-0.5 inline-block h-[1em] w-px -translate-y-[0.06em] animate-pulse bg-white/80 align-middle" />
      </span>
      <span className="group flex size-7 shrink-0 items-center justify-center rounded-full bg-white/20 text-white transition-colors duration-150">
        <HugeiconsIcon
          icon={ArrowUp01Icon}
          size={21}
          strokeWidth={1.5}
          className="opacity-90"
          aria-hidden
        />
      </span>
    </div>
  )
}

function StatementDots() {
  return (
    <div className="hero-statement-dots" aria-hidden="true">
      {STATEMENT_DOT_COLUMNS.map((column) => (
        <div className="hero-statement-dot-column" key={column.id}>
          {column.dots.map((dot) => (
            <span
              className={`hero-statement-dot${dot.mobileOnly ? ' hero-statement-dot--mobile' : ''}`}
              key={`${column.id}-${dot.id}`}
            />
          ))}
        </div>
      ))}
    </div>
  )
}

function HeroStatementSection() {
  return (
    <section className="hero-statement-section relative overflow-hidden bg-white text-zinc-950">
      <StatementDots />
      <div className="hero-statement-heading-wrap relative z-10 mx-auto flex w-full max-w-[1200px] items-center justify-center px-6 md:px-12">
        <h2 className="hero-statement-heading w-full max-w-[1100px] text-center font-sans text-[clamp(42px,5.2vw,106px)] font-medium leading-[0.96] tracking-[-0.015em]">
          {STATEMENT_LINES.map((line, lineIndex) => (
            <span className="hero-statement-line" key={line.join('-')}>
              {line.map((word) => (
                <span className="hero-statement-word" key={word}>
                  {word}
                </span>
              ))}
              {lineIndex < STATEMENT_LINES.length - 1 ? <br /> : null}
            </span>
          ))}
        </h2>
      </div>
    </section>
  )
}

interface HeroScrollAnimationElements {
  hero: HTMLElement
  media: HTMLElement
  content: HTMLElement
  statement: HTMLElement
  headingWrap: HTMLElement
  words: HTMLElement[]
  dotColumns: HTMLElement[]
}

function getHeroScrollAnimationElements(root: HTMLElement): HeroScrollAnimationElements | null {
  const hero = root.querySelector<HTMLElement>('.hero-scroll-section')
  const media = root.querySelector<HTMLElement>('.hero-scroll-media')
  const content = root.querySelector<HTMLElement>('.hero-scroll-content')
  const statement = root.querySelector<HTMLElement>('.hero-statement-section')
  const headingWrap = root.querySelector<HTMLElement>('.hero-statement-heading-wrap')
  const words = Array.from(root.querySelectorAll<HTMLElement>('.hero-statement-word'))
  const dotColumns = Array.from(root.querySelectorAll<HTMLElement>('.hero-statement-dot-column'))

  if (
    !hero ||
    !media ||
    !content ||
    !statement ||
    !headingWrap ||
    words.length === 0 ||
    dotColumns.length < 5
  ) {
    return null
  }

  return { hero, media, content, statement, headingWrap, words, dotColumns }
}

function clamp(value: number, min = 0, max = 1) {
  return Math.min(max, Math.max(min, value))
}

function mapRange(
  inMin: number,
  inMax: number,
  value: number,
  outMin: number,
  outMax: number,
  clampValue = true
) {
  const normalized = (value - inMin) / (inMax - inMin)
  const mapped = outMin + normalized * (outMax - outMin)
  return clampValue ? clamp(mapped, Math.min(outMin, outMax), Math.max(outMin, outMax)) : mapped
}

function getTopTopToBottomTopProgress(element: HTMLElement) {
  const rect = element.getBoundingClientRect()
  return clamp((0 - rect.top) / rect.height)
}

function getTopCenterToBottomTopProgress(element: HTMLElement) {
  const rect = element.getBoundingClientRect()
  const start = window.innerHeight / 2
  return clamp((start - rect.top) / (rect.height + start))
}

function getTopBottomToBottomTopProgress(element: HTMLElement) {
  const rect = element.getBoundingClientRect()
  const start = window.innerHeight
  return clamp((start - rect.top) / (rect.height + start))
}

function getDesktopDots(column: HTMLElement) {
  return Array.from(
    column.querySelectorAll<HTMLElement>('.hero-statement-dot:not(.hero-statement-dot--mobile)')
  )
}

function createStatementDotsTimeline(columns: HTMLElement[]) {
  const [outerLeft, innerLeft, center, innerRight, outerRight] = columns
  const timeline = gsap.timeline({ paused: true })

  const outerLeftDots = getDesktopDots(outerLeft)
  const innerLeftDots = getDesktopDots(innerLeft)
  const centerDots = getDesktopDots(center)
  const innerRightDots = getDesktopDots(innerRight)
  const outerRightDots = getDesktopDots(outerRight)
  const mobileOnlyDots = Array.from(
    columns
      .flatMap((column) =>
        Array.from(column.querySelectorAll<HTMLElement>('.hero-statement-dot--mobile'))
      )
      .values()
  )

  outerLeftDots.forEach((dot, index) => {
    timeline.fromTo(
      dot,
      { x: -300 },
      { x: 0, duration: index === 1 ? 2 : 2.6, ease: 'power2.out' },
      0
    )
  })
  innerLeftDots.forEach((dot, index) => {
    timeline.fromTo(
      dot,
      { x: -300 },
      { x: 0, duration: index === 1 ? 1.3 : 1.69, ease: 'power2.out' },
      0
    )
  })
  centerDots.forEach((dot, index) => {
    timeline.fromTo(
      dot,
      { y: index === 0 ? -100 : 100 },
      { y: 0, duration: 2, ease: 'power2.out' },
      0
    )
  })
  innerRightDots.forEach((dot, index) => {
    timeline.fromTo(
      dot,
      { x: 300 },
      { x: 0, duration: index === 1 ? 1.3 : 1.69, ease: 'power2.out' },
      0
    )
  })
  outerRightDots.forEach((dot, index) => {
    timeline.fromTo(
      dot,
      { x: 300 },
      { x: 0, duration: index === 1 ? 2 : 2.6, ease: 'power2.out' },
      0
    )
  })
  mobileOnlyDots.forEach((dot, index) => {
    timeline.fromTo(
      dot,
      { x: index === 0 ? -300 : 300 },
      { x: 0, duration: 2.6, ease: 'power2.out' },
      0
    )
  })

  return timeline
}

function createStatementWordsTimeline(words: HTMLElement[]) {
  return gsap.fromTo(
    words,
    { opacity: 0.2 },
    {
      opacity: 1,
      delay: 0.3,
      duration: 1,
      ease: 'power2.out',
      paused: true,
      stagger: { amount: 1 },
    }
  )
}

function setupHeroScrollAnimation(root: HTMLElement, reduceMotion: boolean): () => void {
  const elements = getHeroScrollAnimationElements(root)
  if (!elements) return () => {}

  const viewportQuery = window.matchMedia('(max-width: 767px)')
  const dotsTimeline = createStatementDotsTimeline(elements.dotColumns)
  const wordsTimeline = createStatementWordsTimeline(elements.words)

  gsap.set(elements.media, { scale: 1.1, transformOrigin: 'center center' })
  gsap.set(elements.content, { scale: 1, yPercent: 0, transformOrigin: 'center center' })

  if (reduceMotion) {
    gsap.set(elements.content, { clearProps: 'transform' })
    dotsTimeline.progress(1)
    wordsTimeline.progress(1)
    return () => {
      dotsTimeline.kill()
      wordsTimeline.kill()
    }
  }

  let animationFrame = 0
  let disposed = false
  const lenis = new Lenis({
    lerp: 0.1,
    smoothWheel: true,
    syncTouch: false,
  })

  const update = () => {
    const isMobile = viewportQuery.matches
    const heroProgress = getTopTopToBottomTopProgress(elements.hero)
    const heroY = mapRange(0, 1, heroProgress, 0, 40)
    const heroScale = isMobile ? 1 : mapRange(0, 1, heroProgress, 1, 0.8)
    elements.content.style.transform = `translate3d(0, ${heroY}%, 0) scale(${heroScale})`

    const dotsProgress = getTopCenterToBottomTopProgress(elements.statement)
    const dotsEnd = isMobile ? 0.3 : 0.8
    dotsTimeline.progress(mapRange(0, dotsEnd, dotsProgress, 0, 1))

    const wordsProgress = getTopBottomToBottomTopProgress(elements.headingWrap)
    const wordsEnd = isMobile ? 1 : 0.8
    wordsTimeline.progress(mapRange(0, wordsEnd, wordsProgress, 0, 1))
  }

  const raf = (time: number) => {
    if (disposed) return
    lenis.raf(time)
    update()
    animationFrame = window.requestAnimationFrame(raf)
  }

  const handleResize = () => {
    lenis.resize()
    update()
  }

  lenis.on('scroll', update)
  window.addEventListener('resize', handleResize)
  window.addEventListener('scroll', update, { passive: true })
  update()
  animationFrame = window.requestAnimationFrame(raf)

  return () => {
    disposed = true
    window.cancelAnimationFrame(animationFrame)
    window.removeEventListener('resize', handleResize)
    window.removeEventListener('scroll', update)
    lenis.off('scroll', update)
    lenis.destroy()
    dotsTimeline.kill()
    wordsTimeline.kill()
    gsap.set(elements.media, { clearProps: 'transform' })
    gsap.set(elements.content, { clearProps: 'transform' })
    gsap.set(elements.words, { clearProps: 'opacity' })
    gsap.set(elements.dotColumns, { clearProps: 'transform' })
  }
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
 * Hero. A single viewport with the main promise anchored in the lower-left
 * corner and supporting copy offset to the right, echoing an editorial poster
 * composition over the cinematic background.
 */
export function HeroSection() {
  const transitionRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const root = transitionRef.current
    if (!root) return

    const reduceMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    let cleanup = setupHeroScrollAnimation(root, reduceMotionQuery.matches)

    const handleReduceMotionChange = () => {
      cleanup()
      cleanup = setupHeroScrollAnimation(root, reduceMotionQuery.matches)
    }

    reduceMotionQuery.addEventListener('change', handleReduceMotionChange)
    return () => {
      reduceMotionQuery.removeEventListener('change', handleReduceMotionChange)
      cleanup()
    }
  }, [])

  return (
    <div ref={transitionRef} className="hero-transition">
      <section
        data-landing-nav-theme="dark"
        className="hero-scroll-section relative flex h-[calc(100svh+2px)] min-h-[680px] flex-col overflow-hidden bg-zinc-950"
      >
        <video
          className="hero-scroll-media pointer-events-none absolute inset-0 h-full w-full object-cover object-[58%_center] md:object-center"
          poster={heroBackgroundUrl}
          autoPlay
          muted
          loop
          playsInline
          preload="auto"
        >
          <source src={heroBackgroundVideoUrl} type="video/mp4" />
        </video>
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(90deg,rgba(0,0,0,0.50)_0%,rgba(0,0,0,0.34)_44%,rgba(0,0,0,0.42)_100%)]" />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-56 bg-gradient-to-b from-transparent to-black" />

        {SHOW_HERO_PARTICLE_RING ? (
          <ParticleRing className="pointer-events-none absolute inset-0 h-full w-full opacity-50" />
        ) : null}

        <div className="hero-scroll-content relative z-30 flex min-h-0 flex-1 px-6 pb-10 pt-24 md:px-8 md:pb-12">
          <div className="relative flex h-full w-full flex-col justify-end">
            <ScrollReveal
              y={24}
              delay={0.08}
              className="mb-10 max-w-[430px] text-left md:absolute md:right-0 md:top-[47%] md:mb-0 md:max-w-[620px] md:-translate-y-1/2"
            >
              <p className="text-[17px] font-semibold leading-[1.12] tracking-normal text-white drop-shadow-[0_1px_18px_rgba(0,0,0,0.35)] md:text-[22px] md:leading-[1.04]">
                The only AI wealth office in the world grounding generative reasoning in a
                deterministic ledger at scale.
                <br />
                <span className="text-white/60">
                  Unlocking planning capability and decision clarity never thought possible.
                </span>
              </p>

              <div className="mt-8 w-full">
                <TypingPrompt />
              </div>
            </ScrollReveal>

            <ScrollReveal y={24}>
              <h1 className="max-w-[12em] text-left font-sans text-[clamp(44px,3.8vw,84px)] font-medium leading-[0.98] tracking-[-0.015em] text-white drop-shadow-[0_2px_24px_rgba(0,0,0,0.35)]">
                Institutional
                <br />
                financial intelligence.
              </h1>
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
      <HeroStatementSection />
    </div>
  )
}
