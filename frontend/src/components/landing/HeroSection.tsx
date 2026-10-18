import heroBackgroundUrl from '@/assets/landing/hero-background.jpg'
import heroBackgroundVideoUrl from '@/assets/landing/hero-background.mp4'
import type { AttributedAnswer } from '@vestry/runtime-contracts'
import { gsap } from 'gsap'
import Lenis from 'lenis'
import { ArrowUp } from '@/components/icons/AppIcons'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import 'lenis/dist/lenis.css'
import { AttributedAnswerRenderer } from '../widgets'
import { ParticleRing } from './ParticleRing'
import { DEMO_CHECKUP_ANSWER } from './feature-sections/demo-data/citation'
import {
  DEMO_CASH_ANSWER,
  DEMO_CASH_QUESTION,
  DEMO_TOKYO_ANSWER,
  DEMO_TOKYO_QUESTION,
} from './feature-sections/demo-data/heroAnswers'
import { ScrollReveal } from './motion'
import { HeroStatementSection } from './HeroStatementSection'

/** Set false to hide the hero answer triptych while iterating on layout. */
const SHOW_HERO_ANSWER_TRIPTYCH = false
/** Set false to hide the particle ring while iterating on layout. */
const SHOW_HERO_PARTICLE_RING = false

/**
 * Local typographic scale-down for the answer. `AttributedAnswerRenderer` is
 * the shared chat surface (15px / leading-7); on the landing hero we want it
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
        <span className="ml-0.5 inline-block h-[1em] w-px -translate-y-[0.06em] animate-pulse bg-background/80 align-middle" />
      </span>
      <span className="group flex size-7 shrink-0 items-center justify-center rounded-full bg-background/20 text-white transition-colors duration-150">
        <ArrowUp size={21} strokeWidth={1.5} className="opacity-90" aria-hidden />
      </span>
    </div>
  )
}

interface HeroScrollAnimationElements {
  hero: HTMLElement
  media: HTMLElement
  content: HTMLElement
}

function getHeroScrollAnimationElements(root: HTMLElement): HeroScrollAnimationElements | null {
  const hero = root.querySelector<HTMLElement>('.hero-scroll-section')
  const media = root.querySelector<HTMLElement>('.hero-scroll-media')
  const content = root.querySelector<HTMLElement>('.hero-scroll-content')

  if (!hero || !media || !content) return null
  return { hero, media, content }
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

function setupHeroScrollAnimation(root: HTMLElement, reduceMotion: boolean): () => void {
  const elements = getHeroScrollAnimationElements(root)
  if (!elements) return () => {}

  const viewportQuery = window.matchMedia('(max-width: 767px)')

  gsap.set(elements.media, { scale: 1.1, transformOrigin: 'center center' })
  gsap.set(elements.content, { scale: 1, yPercent: 0, transformOrigin: 'center center' })

  if (reduceMotion) {
    gsap.set(elements.content, { clearProps: 'transform' })
    return () => {}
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
    gsap.set(elements.media, { clearProps: 'transform' })
    gsap.set(elements.content, { clearProps: 'transform' })
  }
}

interface AnswerCardProps {
  question: string
  answer: AttributedAnswer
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
function AnswerCard({ question, answer, roomy = false, questionAlign = 'right' }: AnswerCardProps) {
  return (
    <div
      className={`h-full overflow-hidden rounded-t-[24px] bg-background pt-7 ring-1 ring-foreground/[0.06] shadow-[0_1px_2px_rgba(0,0,0,0.04),0_30px_70px_-42px_rgba(0,0,0,0.3)] ${
        roomy ? 'px-6 md:px-14 md:pt-10' : 'px-6 md:px-8'
      }`}
    >
      <div className={`flex ${questionAlign === 'left' ? 'justify-start' : 'justify-end'}`}>
        <div className="w-fit max-w-[88%] rounded-2xl bg-surface-soft px-4 py-2.5 text-left text-[14px] font-normal leading-relaxed text-foreground md:text-[15px]">
          {question}
        </div>
      </div>

      <div className={`mt-6 ${COMPACT_ANSWER_TYPOGRAPHY}`}>
        <AttributedAnswerRenderer
          source={{
            kind: 'canonical',
            itemId: answer.document.document_id,
            revealOrigin: 'immediate',
            document: answer.document,
            attribution: answer.attribution,
          }}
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
                  <div className="absolute inset-0 rounded-t-[24px] bg-background" />
                  <div className="relative h-full [mask-image:linear-gradient(to_right,#000_0%,#000_42%,transparent_72%)] [-webkit-mask-image:linear-gradient(to_right,#000_0%,#000_42%,transparent_72%)]">
                    <AnswerCard
                      question={DEMO_TOKYO_QUESTION}
                      answer={DEMO_TOKYO_ANSWER}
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
                  <div className="absolute inset-0 rounded-t-[24px] bg-background" />
                  <div className="relative h-full [mask-image:linear-gradient(to_left,#000_0%,#000_42%,transparent_72%)] [-webkit-mask-image:linear-gradient(to_left,#000_0%,#000_42%,transparent_72%)]">
                    <AnswerCard question={DEMO_CASH_QUESTION} answer={DEMO_CASH_ANSWER} roomy />
                  </div>
                </div>
              </ScrollReveal>

              {/* Centre — full financial check-up, tallest, above the flanks. */}
              <ScrollReveal y={32} delay={0.3} className="relative z-10 h-full">
                <AnswerCard
                  question="Give me a full read on my finances — am I actually on track?"
                  answer={DEMO_CHECKUP_ANSWER}
                  roomy
                />
              </ScrollReveal>
            </div>

            {/* Fade every card's foot into the page — part of the hero visual */}
            <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 h-44 bg-gradient-to-b from-transparent via-background/80 to-background" />
          </div>
        ) : null}
      </section>
      <HeroStatementSection />
    </div>
  )
}
