import {
  type MotionValue,
  motion,
  useMotionValueEvent,
  useScroll,
  useTransform,
} from 'framer-motion'
import { useRef, useState } from 'react'

// =============================================================================
// ARCHITECTURE — Two-agent verifier (A) backed by fact→cite→verify (D)
// =============================================================================
//
// Replaces the previous 4-agent dotmatrix narrative. The story now matches the
// real LangGraph topology: one synthesis agent generates with tools, one
// verification agent (Guardian) audits the generated answer against a typed
// fact ledger before it reaches the user.
//
// Visual: scroll-pinned split-screen. Left panel (Generator) writes a sample
// answer with inline fact tags. Right panel (Verifier) ticks through each
// claim, verifying or re-citing. Below: the three-stage pipeline diagram.
// =============================================================================

// Total scroll height for this section: intro + write + verify + pipeline + outro
const SECTION_HEIGHT = '420vh'

// -----------------------------------------------------------------------------
// Sample data — a realistic Vestry response, broken into typed claims.
// Each segment is either prose (revealed during the "write" phase) or a fact
// reference (also revealed but visually distinguished as a citation tag).
// -----------------------------------------------------------------------------

interface AnswerSegment {
  text: string
  fact?: string
}

const ANSWER_SEGMENTS: AnswerSegment[] = [
  { text: 'Your current cash position is ' },
  { text: '$48,200', fact: 'q001' },
  { text: ' against an average outflow of ' },
  { text: '$4,090 / month', fact: 'q002' },
  { text: '. That puts your runway at ' },
  { text: '11.8 months', fact: 'q003' },
  { text: '. Your Q2 RSU vest of ' },
  { text: '$14,500 gross', fact: 's007' },
  { text: ' extends that to ' },
  { text: '15.3 months', fact: 'q008' },
  { text: ' assuming current FX holds.' },
]

// -----------------------------------------------------------------------------
// Verifier output — what Guardian does with each claim. Order matches the
// generator output so the user sees a 1:1 correspondence.
// -----------------------------------------------------------------------------

interface ClaimVerdict {
  fact: string
  label: string
  verdict: 'verified' | 'recomputed' | 'recited'
  source: string
}

const CLAIM_VERDICTS: ClaimVerdict[] = [
  { fact: 'q001', label: 'cash position = $48,200', verdict: 'verified', source: 'ledger · 4 accounts' },
  { fact: 'q002', label: 'monthly outflow = $4,090', verdict: 'verified', source: 'ledger · 90-day mean' },
  { fact: 'q003', label: 'runway = 11.8 months', verdict: 'recomputed', source: 'derived · 11.7848 → rounded' },
  { fact: 's007', label: 'RSU vest = $14,500 gross', verdict: 'recited', source: 'web · employer FAQ' },
  { fact: 'q008', label: 'extended runway = 15.3 months', verdict: 'recomputed', source: 'derived · 15.343 → rounded' },
]

// =============================================================================
// MAIN SECTION
// =============================================================================

export function ArchitectureSection() {
  const sectionRef = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({
    target: sectionRef as React.RefObject<HTMLElement>,
    offset: ['start start', 'end end'],
  })

  // Five phases inside this section:
  //   0.00 – 0.18   intro fades in
  //   0.18 – 0.42   generator panel writes answer (left)
  //   0.42 – 0.66   verifier panel ticks through claims (right)
  //   0.66 – 0.86   pipeline diagram reveals
  //   0.86 – 1.00   outro line lands

  const introOpacity = useTransform(scrollYProgress, [0, 0.05, 0.16, 0.22], [0, 1, 1, 0])
  const introY = useTransform(scrollYProgress, [0, 0.16, 0.22], [40, 0, -40])

  const generatorOpacity = useTransform(scrollYProgress, [0.16, 0.22, 0.66, 0.72], [0, 1, 1, 0.4])
  const generatorY = useTransform(scrollYProgress, [0.16, 0.22], [60, 0])

  const verifierOpacity = useTransform(scrollYProgress, [0.40, 0.46, 0.66, 0.72], [0, 1, 1, 0.4])
  const verifierY = useTransform(scrollYProgress, [0.40, 0.46], [60, 0])

  const writeProgress = useTransform(scrollYProgress, [0.20, 0.42], [0, 1])
  const verifyProgress = useTransform(scrollYProgress, [0.44, 0.66], [0, 1])

  const pipelineOpacity = useTransform(scrollYProgress, [0.66, 0.74, 0.88, 0.94], [0, 1, 1, 0])
  const pipelineY = useTransform(scrollYProgress, [0.66, 0.74], [40, 0])

  const outroOpacity = useTransform(scrollYProgress, [0.88, 0.94, 1], [0, 1, 1])
  const outroY = useTransform(scrollYProgress, [0.88, 0.94], [40, 0])

  return (
    <section
      id="how-it-thinks"
      ref={sectionRef}
      className="relative bg-[#f5f4f0]"
      style={{ height: SECTION_HEIGHT }}
    >
      <div className="sticky top-0 h-screen overflow-hidden">
        {/* Background hairline split — only visible during write/verify */}
        <SplitBackdrop progress={scrollYProgress} />

        {/* INTRO */}
        <motion.div
          style={{ opacity: introOpacity, y: introY }}
          className="absolute inset-0 flex items-center justify-center px-6 md:px-12"
        >
          <div className="max-w-[1100px] mx-auto w-full text-center">
            <div className="flex items-center justify-center gap-4 mb-10">
              <span className="text-[11px] text-zinc-400 tracking-tight">03</span>
              <div className="w-12 h-px bg-zinc-300/60" />
              <span className="text-[11px] text-zinc-400 tracking-tight">how it actually thinks</span>
            </div>
            <h2 className="text-5xl md:text-7xl lg:text-[6.5rem] font-sans tracking-tighter text-zinc-900 mb-8 leading-[0.96]">
              One agent writes.
              <br />
              <span className="text-zinc-400">Another agent challenges.</span>
            </h2>
            <p className="text-zinc-500 text-[16px] md:text-[18px] max-w-[56ch] mx-auto leading-[1.7] font-light tracking-tight">
              Every answer is generated, then audited by a second model whose only job is to dispute
              the first. Nothing reaches you that has not been challenged.
            </p>
          </div>
        </motion.div>

        {/* GENERATOR + VERIFIER — split-screen */}
        <div className="absolute inset-0 px-6 md:px-12 pt-32 pb-20 pointer-events-none">
          <div className="max-w-[1500px] mx-auto h-full grid grid-cols-1 lg:grid-cols-2 gap-8 lg:gap-12">
            {/* LEFT: GENERATOR */}
            <motion.div
              style={{ opacity: generatorOpacity, y: generatorY }}
              className="flex flex-col h-full"
            >
              <PanelHeader index="01" label="generator" sublabel="synthesis · LangGraph node" />
              <GeneratorPanel progress={writeProgress} />
            </motion.div>

            {/* RIGHT: VERIFIER */}
            <motion.div
              style={{ opacity: verifierOpacity, y: verifierY }}
              className="flex flex-col h-full"
            >
              <PanelHeader index="02" label="verifier" sublabel="guardian · separate model" />
              <VerifierPanel progress={verifyProgress} />
            </motion.div>
          </div>
        </div>

        {/* PIPELINE — fact → cite → verify */}
        <motion.div
          style={{ opacity: pipelineOpacity, y: pipelineY }}
          className="absolute inset-0 flex items-center justify-center px-6 md:px-12"
        >
          <PipelineDiagram />
        </motion.div>

        {/* OUTRO */}
        <motion.div
          style={{ opacity: outroOpacity, y: outroY }}
          className="absolute inset-0 flex items-center justify-center px-6 md:px-12"
        >
          <div className="max-w-[900px] mx-auto w-full text-center">
            <p className="text-2xl md:text-4xl lg:text-5xl font-sans tracking-tighter text-zinc-400 leading-[1.15] font-light">
              Most LLM products ship the first draft.
              <br />
              <span className="text-zinc-900">We ship the audit.</span>
            </p>
          </div>
        </motion.div>
      </div>
    </section>
  )
}

// =============================================================================
// SPLIT BACKDROP — vertical hairline that fades in during the active phases
// =============================================================================

function SplitBackdrop({ progress }: { progress: MotionValue<number> }) {
  const opacity = useTransform(progress, [0.18, 0.24, 0.66, 0.72], [0, 1, 1, 0])
  return (
    <motion.div
      style={{ opacity }}
      aria-hidden
      className="absolute inset-0 pointer-events-none hidden lg:block"
    >
      <div className="absolute left-1/2 top-0 bottom-0 w-px bg-zinc-200/80 -translate-x-1/2" />
    </motion.div>
  )
}

// =============================================================================
// PANEL HEADER — shared header for Generator and Verifier
// =============================================================================

function PanelHeader({
  index,
  label,
  sublabel,
}: {
  index: string
  label: string
  sublabel: string
}) {
  return (
    <div className="flex items-baseline justify-between mb-6 pb-4 border-b border-zinc-200/80">
      <div className="flex items-baseline gap-3">
        <span className="text-[10px] text-zinc-400 tracking-tight tabular-nums">{index}</span>
        <span className="text-[13px] text-zinc-900 tracking-tight uppercase font-light">
          {label}
        </span>
      </div>
      <span className="text-[10px] text-zinc-400 tracking-tight font-mono">{sublabel}</span>
    </div>
  )
}

// =============================================================================
// GENERATOR PANEL — answer written progressively, with inline fact tags
// =============================================================================

function GeneratorPanel({ progress }: { progress: MotionValue<number> }) {
  const total = ANSWER_SEGMENTS.length
  return (
    <div className="flex-1 bg-white/40 border border-zinc-200/60 p-6 md:p-8 overflow-hidden">
      <div className="flex items-center gap-2 mb-5 pb-4 border-b border-zinc-100">
        <span className="w-1.5 h-1.5 rounded-full bg-emerald-700/70 animate-pulse" />
        <span className="text-[10px] text-zinc-400 tracking-tight uppercase">streaming</span>
      </div>
      <p className="text-[15px] md:text-[17px] leading-[1.85] tracking-tight text-zinc-900 font-light">
        {ANSWER_SEGMENTS.map((seg, i) => {
          const start = i / total
          const end = Math.min(start + 1.5 / total, 1)
          return (
            <GeneratorSegment
              key={`${seg.text}-${i}`}
              segment={seg}
              range={[start, end]}
              progress={progress}
            />
          )
        })}
      </p>
    </div>
  )
}

function GeneratorSegment({
  segment,
  range,
  progress,
}: {
  segment: AnswerSegment
  range: [number, number]
  progress: MotionValue<number>
}) {
  const opacity = useTransform(progress, range, [0, 1])
  const y = useTransform(progress, range, [4, 0])

  if (segment.fact) {
    return (
      <motion.span style={{ opacity, y }} className="inline-flex items-baseline gap-1">
        <span className="text-zinc-900 font-normal">{segment.text}</span>
        <span className="text-[10px] text-zinc-400 font-mono tracking-tight align-super">
          [fact:{segment.fact}]
        </span>
      </motion.span>
    )
  }
  return (
    <motion.span style={{ opacity, y }} className="inline">
      {segment.text}
    </motion.span>
  )
}

// =============================================================================
// VERIFIER PANEL — claim-by-claim audit
// =============================================================================

function VerifierPanel({ progress }: { progress: MotionValue<number> }) {
  const total = CLAIM_VERDICTS.length
  return (
    <div className="flex-1 bg-zinc-950 border border-zinc-900 p-6 md:p-8 overflow-hidden flex flex-col">
      <div className="flex items-center justify-between mb-5 pb-4 border-b border-zinc-800">
        <div className="flex items-center gap-2">
          <span className="w-1.5 h-1.5 rounded-full bg-amber-400/80" />
          <span className="text-[10px] text-zinc-500 tracking-tight uppercase">auditing</span>
        </div>
        <VerifierCounter progress={progress} total={total} />
      </div>
      <div className="space-y-3 flex-1">
        {CLAIM_VERDICTS.map((claim, i) => {
          const start = i / total
          const end = Math.min(start + 1.5 / total, 1)
          return (
            <VerdictRow
              key={claim.fact}
              claim={claim}
              range={[start, end]}
              progress={progress}
            />
          )
        })}
      </div>
      <div className="mt-6 pt-5 border-t border-zinc-800">
        <FinalSummary progress={progress} />
      </div>
    </div>
  )
}

function VerifierCounter({
  progress,
  total,
}: {
  progress: MotionValue<number>
  total: number
}) {
  const [count, setCount] = useState(0)
  useMotionValueEvent(progress, 'change', (v) => {
    setCount(Math.min(total, Math.floor(v * total + 0.001)))
  })
  return (
    <span className="text-[10px] text-zinc-500 tracking-tight font-mono tabular-nums">
      {String(count).padStart(2, '0')} / {String(total).padStart(2, '0')}
    </span>
  )
}

function VerdictRow({
  claim,
  range,
  progress,
}: {
  claim: ClaimVerdict
  range: [number, number]
  progress: MotionValue<number>
}) {
  const opacity = useTransform(progress, range, [0.06, 1])
  const x = useTransform(progress, range, [12, 0])

  const verdictStyles: Record<ClaimVerdict['verdict'], { dot: string; label: string; text: string }> = {
    verified: { dot: 'bg-emerald-400', label: 'verified', text: 'text-emerald-300' },
    recomputed: { dot: 'bg-sky-400', label: 'recomputed', text: 'text-sky-300' },
    recited: { dot: 'bg-amber-400', label: 're-cited', text: 'text-amber-300' },
  }
  const v = verdictStyles[claim.verdict]

  return (
    <motion.div
      style={{ opacity, x }}
      className="border-l-2 border-zinc-800 pl-4 py-1.5 will-change-transform"
    >
      <div className="flex items-baseline justify-between gap-3 mb-1">
        <span className="text-[10px] text-zinc-500 font-mono tracking-tight">
          fact:{claim.fact}
        </span>
        <span className="inline-flex items-center gap-1.5 text-[10px] tracking-tight">
          <span className={`w-1.5 h-1.5 rounded-full ${v.dot}`} />
          <span className={v.text}>{v.label}</span>
        </span>
      </div>
      <div className="text-[13px] text-zinc-200 font-light tracking-tight leading-relaxed">
        {claim.label}
      </div>
      <div className="text-[10px] text-zinc-500 font-mono tracking-tight mt-1">
        {claim.source}
      </div>
    </motion.div>
  )
}

function FinalSummary({ progress }: { progress: MotionValue<number> }) {
  const opacity = useTransform(progress, [0.85, 1], [0, 1])
  return (
    <motion.div style={{ opacity }} className="text-[11px] text-zinc-400 tracking-tight font-mono">
      <span className="text-emerald-300">5 claims</span> ·{' '}
      <span className="text-emerald-300">2 verified</span> ·{' '}
      <span className="text-sky-300">2 recomputed</span> ·{' '}
      <span className="text-amber-300">1 re-cited</span> ·{' '}
      <span className="text-zinc-500">0 hallucinated</span>
    </motion.div>
  )
}

// =============================================================================
// PIPELINE DIAGRAM — fact → cite → verify
// =============================================================================

interface PipelineStep {
  num: string
  title: string
  body: string
}

const PIPELINE: PipelineStep[] = [
  {
    num: '01',
    title: 'Fact',
    body:
      'Every number the generator produces is captured into a typed ledger row — value, unit, source, timestamp.',
  },
  {
    num: '02',
    title: 'Cite',
    body:
      'Each claim in the prose is bound to its ledger row by id. Unbound numbers do not survive the next step.',
  },
  {
    num: '03',
    title: 'Verify',
    body:
      'A separate model walks every cited claim, recomputes derived ones, and flags or removes anything it cannot trust.',
  },
]

function PipelineDiagram() {
  return (
    <div className="max-w-[1300px] mx-auto w-full">
      <div className="flex items-center gap-4 mb-12 justify-center">
        <span className="text-[11px] text-zinc-400 tracking-tight">03 · b</span>
        <div className="w-12 h-px bg-zinc-300/60" />
        <span className="text-[11px] text-zinc-400 tracking-tight">the inner loop</span>
      </div>
      <h3 className="text-3xl md:text-5xl lg:text-[3.5rem] font-sans tracking-tighter text-zinc-900 leading-[1.05] mb-3 text-center">
        Fact &nbsp;·&nbsp; Cite &nbsp;·&nbsp; Verify.
      </h3>
      <p className="text-zinc-500 text-[14px] md:text-[16px] font-light tracking-tight max-w-[58ch] mx-auto text-center mb-14 leading-[1.7]">
        Three deterministic steps that turn an LLM stream into something you can stake a decision
        on.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-px bg-zinc-200/70 border border-zinc-200/70">
        {PIPELINE.map((step, i) => (
          <div
            key={step.num}
            className="bg-[#f5f4f0] p-7 md:p-9 flex flex-col gap-4 min-h-[220px]"
          >
            <div className="flex items-baseline justify-between">
              <span className="text-[10px] text-zinc-400 tracking-tight tabular-nums">
                {step.num}
              </span>
              {i < PIPELINE.length - 1 && (
                <span className="text-zinc-300 hidden md:inline" aria-hidden>
                  →
                </span>
              )}
            </div>
            <h4 className="text-2xl md:text-[28px] font-sans tracking-tight text-zinc-900">
              {step.title}
            </h4>
            <p className="text-[13px] md:text-[14px] text-zinc-600 font-light tracking-tight leading-[1.65]">
              {step.body}
            </p>
          </div>
        ))}
      </div>
    </div>
  )
}
