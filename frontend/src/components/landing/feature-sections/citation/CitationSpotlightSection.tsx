import citationBackgroundUrl from '@/assets/landing/citation-background.png'
import { AttributedAnswerRenderer } from '@/components/widgets'
import { cn } from '@/lib/utils'
import { motion, useScroll, useTransform } from 'framer-motion'
import { useLayoutEffect, useRef } from 'react'

import { ScrollReveal } from '../../motion'
import {
  DEMO_CHECKUP_ANSWER,
  LEDGER_ADVANTAGE_POINTS,
  SPOTLIGHT_ANSWER_TYPOGRAPHY,
  SPOTLIGHT_STATIC_CARDS,
} from '../demo-data/citation'
import { setupCitationAdvantageTransitionAnimation } from './animation'

const sourceLabels = {
  quant: 'Quant',
  calc: 'Calculation',
  scout: 'Scout',
  ledger: 'Ledger',
  web: 'Web',
  user: 'User input',
} as const

function SpotlightStaticHoverCards() {
  return (
    <div className="pointer-events-none absolute inset-0 z-20 hidden lg:block" aria-hidden>
      {SPOTLIGHT_STATIC_CARDS.map((card) => {
        const evidence = DEMO_CHECKUP_ANSWER.attribution.evidence.find(
          (item) => item.evidence_id === card.evidenceId
        )
        if (!evidence) return null

        return (
          <div
            key={card.evidenceId}
            className={cn('absolute w-[252px] origin-top-left', card.className)}
          >
            <div className="overflow-hidden rounded-xl border border-white/15 bg-zinc-950/75 text-zinc-100 shadow-[0_22px_60px_-24px_rgba(0,0,0,0.65)] backdrop-blur-xl">
              <div className="border-b border-white/10 px-4 py-3">
                <p className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
                  Attributed evidence
                </p>
                <p className="mt-1 text-[12px] font-medium leading-4 text-zinc-200">
                  {evidence.label}
                </p>
                <p className="mt-1 text-[16px] font-semibold tabular-nums text-white">
                  {evidence.display_value}
                </p>
              </div>
              <dl className="grid grid-cols-[3.5rem_minmax(0,1fr)] gap-x-2 gap-y-1 px-4 py-3 text-[10px] leading-4">
                <dt className="text-zinc-500">Source</dt>
                <dd className="text-zinc-300">{sourceLabels[evidence.source]}</dd>
                <dt className="text-zinc-500">Tool</dt>
                <dd className="truncate font-mono text-zinc-400">{evidence.tool_name}</dd>
              </dl>
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function CitationSpotlightSection() {
  const revealRef = useRef<HTMLElement>(null)
  const { scrollYProgress } = useScroll({
    target: revealRef,
    offset: ['start end', 'start start'],
  })
  const revealY = useTransform(scrollYProgress, [0, 0.99], ['-34%', '0%'])

  useLayoutEffect(() => {
    const root = revealRef.current
    if (!root) return

    const reduceMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    let cleanup = setupCitationAdvantageTransitionAnimation(root, reduceMotionQuery.matches)

    const handleReduceMotionChange = () => {
      cleanup()
      cleanup = setupCitationAdvantageTransitionAnimation(root, reduceMotionQuery.matches)
    }

    reduceMotionQuery.addEventListener('change', handleReduceMotionChange)
    return () => {
      reduceMotionQuery.removeEventListener('change', handleReduceMotionChange)
      cleanup()
    }
  }, [])

  return (
    <section
      ref={revealRef}
      id="citation"
      data-landing-nav-theme="dark"
      className="landing-icomat-reveal-section relative overflow-hidden bg-zinc-950 px-6 pb-64 pt-52 md:px-12 md:pb-80 md:pt-72 lg:pb-96 lg:pt-80"
    >
      <div className="pointer-events-none absolute inset-0 z-0" aria-hidden>
        <img
          src={citationBackgroundUrl}
          alt=""
          className="h-full w-full object-cover object-top opacity-70 saturate-[0.9]"
        />
        <div className="absolute inset-0 bg-zinc-950/32" />
        <div className="absolute inset-0 bg-gradient-to-b from-zinc-950/5 via-zinc-950/42 to-zinc-950/92" />
        <div className="absolute inset-0 bg-gradient-to-r from-zinc-950/38 via-transparent to-zinc-950/45" />
      </div>
      <motion.div
        className="landing-icomat-reveal-content relative z-10 w-full"
        style={{ y: revealY }}
      >
        <ScrollReveal y={32} delay={0.1} className="relative mx-auto max-w-[760px]">
          <div className="relative">
            <div
              className="relative max-h-[760px] overflow-hidden"
              style={{
                WebkitMaskImage:
                  'linear-gradient(to bottom, transparent 0, black 56px, black calc(100% - 56px), transparent 100%)',
                maskImage:
                  'linear-gradient(to bottom, transparent 0, black 56px, black calc(100% - 56px), transparent 100%)',
              }}
            >
              <div className={SPOTLIGHT_ANSWER_TYPOGRAPHY}>
                <AttributedAnswerRenderer answer={DEMO_CHECKUP_ANSWER} />
              </div>
            </div>
            <SpotlightStaticHoverCards />
          </div>
        </ScrollReveal>

        <ScrollReveal y={34} delay={0.06} className="mx-auto mt-24 max-w-[760px] md:mt-32">
          <p className="mb-3 text-[14px] font-medium leading-none text-zinc-500">The difference</p>
          <p className="text-[20px] font-semibold leading-[1.18] text-zinc-500 md:text-[24px]">
            <span className="text-zinc-300">Ledger-native design.</span> Because Vestry is built on
            the ledger, numbers are never just floating figures. They move through your workflow as
            active facts with their source attached, not as unlinked values.
          </p>
        </ScrollReveal>

        <ScrollReveal
          y={36}
          delay={0.08}
          className="landing-advantage-transition-trigger mx-auto mt-32 w-full md:mt-44 md:max-w-[calc(100%_-_288px)]"
        >
          <div className="landing-advantage-transition-content grid w-full gap-14 md:grid-cols-[0.9fr_1fr] md:gap-24 lg:gap-36">
            <div className="max-w-[500px]">
              <p className="text-[18px] font-semibold leading-tight text-zinc-300 md:text-[20px]">
                Our advantage
              </p>
              <h2 className="mt-6 text-[40px] font-semibold leading-[0.95] text-zinc-200 text-balance md:text-[60px] lg:text-[72px]">
                Ledger-native Intelligence
              </h2>
              <p className="mt-8 text-[20px] font-semibold leading-[1.1] text-zinc-400 md:text-[24px]">
                By treating accounts, assets, tax identities, and decision histories as structured
                objects, the platform creates a bounded financial state space for AI models. This
                setup ensures that while the model works within a safe, structured arena, all
                simulation and execution remain strictly deterministic.
              </p>
            </div>

            <div className="max-w-[660px] md:justify-self-end md:pt-1">
              <div className="space-y-9">
                {LEDGER_ADVANTAGE_POINTS.map((point) => (
                  <div key={point.title}>
                    <h3 className="text-[20px] font-semibold leading-none text-zinc-200 md:text-[22px]">
                      {point.title}
                    </h3>
                    <p className="mt-2 text-[19px] font-semibold leading-[1.06] text-zinc-500 md:text-[21px]">
                      {point.body}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </ScrollReveal>
      </motion.div>
    </section>
  )
}
