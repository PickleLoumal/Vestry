/**
 * Education-funding methodology — rendered as a formal academic working paper.
 * Source of truth: docs/research/2026-06-20-education-funding-methodology/
 * PAPER-draft-v3.md (abstract, §1–§7, references) and STAGE1-research-synthesis.md.
 *
 * The prose, structure, in-text citations (APA 7th), numbered equations, figures,
 * and tables follow the paper directly; every monetary figure is audited output
 * of the companion scripts, surfaced through `educationCapitalModel.ts` so the
 * article cannot drift from the engine. Serif body for a journal reading feel;
 * zinc grayscale; KaTeX restyled to inherit currentColor.
 */

import { cn } from '@/lib/utils'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import type { ReactNode } from 'react'
import {
  type AcademicReference,
  EDUCATION_BASE_LIABILITY,
  EDUCATION_DATA_SOURCES,
  EDUCATION_DEBENTURE,
  EDUCATION_DECOMPOSITION,
  EDUCATION_DISCOUNT_SENSITIVITY,
  EDUCATION_FEASIBILITY,
  EDUCATION_GLIDE_PATH,
  EDUCATION_HONEST,
  EDUCATION_HONEST_PATHS,
  EDUCATION_NAIVE,
  EDUCATION_REFERENCES,
  EDUCATION_SLEEVES,
  EDUCATION_STOCHASTIC,
  splitEducationLiabilityByCurrency,
} from './educationCapitalModel'

// ---------------------------------------------------------------------------
// Formatters — tabular HKD throughout.
// ---------------------------------------------------------------------------

const fmtM = (value: number) => `HK$${(value / 1_000_000).toFixed(2)}M`
const fmtK = (value: number) => `HK$${Math.round(value / 1_000)}k`
const pct1 = (value: number) => `${(value * 100).toFixed(1)}%`
const pct0 = (value: number) => `${Math.round(value * 100)}%`
const pctSmart = (value: number) => {
  const percent = value * 100
  return `${Number.isInteger(percent) ? percent.toFixed(0) : percent.toFixed(1)}%`
}

// ---------------------------------------------------------------------------
// KaTeX helpers — render LaTeX to zinc-styled HTML (katex inherits currentColor).
// ---------------------------------------------------------------------------

function KatexInline({ tex }: { tex: string }) {
  const html = katex.renderToString(tex, { throwOnError: false, displayMode: false })
  return (
    <span
      className="align-middle text-inherit [&_.katex]:text-[1em]"
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

function Equation({ tex, label }: { tex: string; label: string }) {
  const html = katex.renderToString(tex, { throwOnError: false, displayMode: true })
  return (
    <div className="my-6 flex items-center gap-4">
      <div
        className="min-w-0 flex-1 overflow-x-auto text-[15px] leading-none text-zinc-800 [&_.katex-display]:my-0 [&_.katex]:text-inherit"
        // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
        dangerouslySetInnerHTML={{ __html: html }}
      />
      <span className="shrink-0 font-serif text-[13px] tabular-nums text-zinc-400">{label}</span>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Academic typographic primitives.
// ---------------------------------------------------------------------------

function SectionHeading({ n, title, id }: { n: string; title: string; id?: string }) {
  return (
    <h2
      id={id}
      className="mt-16 scroll-mt-24 border-b border-zinc-200 pb-2 font-serif text-[22px] font-semibold leading-tight tracking-tight text-zinc-950 md:text-[24px]"
    >
      <span className="mr-3 tabular-nums text-zinc-400">{n}</span>
      {title}
    </h2>
  )
}

function SubHeading({ n, title }: { n: string; title: string }) {
  return (
    <h3 className="mt-10 font-serif text-[17px] font-semibold leading-snug tracking-tight text-zinc-900">
      <span className="mr-2.5 tabular-nums text-zinc-400">{n}</span>
      {title}
    </h3>
  )
}

function P({ children }: { children: ReactNode }) {
  return (
    <p className="mt-4 font-serif text-[16px] leading-[1.72] tracking-[-0.003em] text-zinc-700">
      {children}
    </p>
  )
}

function Figure({
  n,
  caption,
  children,
}: {
  n: number
  caption: ReactNode
  children: ReactNode
}) {
  return (
    <figure className="my-8">
      <div className="rounded-lg border border-zinc-200 bg-white p-5">{children}</div>
      <figcaption className="mt-3 font-serif text-[13.5px] leading-[1.55] text-zinc-500">
        <span className="font-semibold text-zinc-700">Figure {n}.</span> {caption}
      </figcaption>
    </figure>
  )
}

function TableCaption({ n, caption }: { n: number; caption: ReactNode }) {
  return (
    <div className="mb-3 font-serif text-[13.5px] leading-[1.55] text-zinc-500">
      <span className="font-semibold text-zinc-700">Table {n}.</span> {caption}
    </div>
  )
}

function Swatch({ className, label }: { className: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cn('size-2 rounded-[2px]', className)} aria-hidden />
      {label}
    </span>
  )
}

// ---------------------------------------------------------------------------
// Figure 1 — Liability cash-flow ladder (per-year nominal outflow bars).
// ---------------------------------------------------------------------------

function LiabilityLadderFigure() {
  const years = Object.keys(EDUCATION_BASE_LIABILITY)
    .map(Number)
    .sort((a, b) => a - b)
  const max = Math.max(...years.map((y) => EDUCATION_BASE_LIABILITY[y]))
  const W = 520
  const H = 200
  const padT = 12
  const padB = 24
  const gap = 4
  const barW = (W - (years.length - 1) * gap) / years.length
  const plotH = H - padT - padB
  const labelYears = new Set([2026, 2029, 2038, 2042, 2045])

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="w-full"
      role="img"
      aria-label="Annual nominal education outflow, 2026 to 2045"
    >
      {years.map((year, i) => {
        const totalVal = EDUCATION_BASE_LIABILITY[year]
        const x = i * (barW + gap)
        const isPeak = year === EDUCATION_HONEST.peakYear
        const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(year, totalVal)
        const hkdHeight = (hkdVal / max) * plotH
        const usdHeight = (usdVal / max) * plotH

        return (
          <g key={year}>
            {hkdVal > 0 && (
              <rect
                x={x}
                y={padT + plotH - hkdHeight}
                width={barW}
                height={hkdHeight}
                rx={1}
                className="fill-zinc-300"
              />
            )}
            {usdVal > 0 && (
              <rect
                x={x}
                y={padT + plotH - hkdHeight - usdHeight}
                width={barW}
                height={usdHeight}
                rx={1}
                className={isPeak ? 'fill-zinc-900' : 'fill-zinc-500'}
              />
            )}
            {labelYears.has(year) ? (
              <text
                x={x + barW / 2}
                y={H - 8}
                textAnchor="middle"
                className={cn('fill-zinc-400 text-[9px]', isPeak && 'fill-zinc-700')}
              >
                {`'${String(year).slice(2)}`}
              </text>
            ) : null}
          </g>
        )
      })}
    </svg>
  )
}

// ---------------------------------------------------------------------------
// Figure 2 — Two-sleeve glide path (equity → bond → cash stacked area).
// ---------------------------------------------------------------------------

function GlidePathFigure() {
  const stages = EDUCATION_GLIDE_PATH
  const W = 520
  const H = 200
  const padT = 10
  const padB = 24
  const plotH = H - padT - padB
  const xAt = (i: number) => (i / (stages.length - 1)) * W
  const yAt = (v: number) => padT + plotH - (v / 100) * plotH

  const equityTop = stages.map((s) => s.equity)
  const bondTop = stages.map((s) => s.equity + s.bond)

  const areaPath = (tops: number[], bottoms: number[]) => {
    const up = tops.map((v, i) => `${i === 0 ? 'M' : 'L'}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`)
    const down = []
    for (let i = bottoms.length - 1; i >= 0; i -= 1) {
      down.push(`L${xAt(i).toFixed(1)},${yAt(bottoms[i]).toFixed(1)}`)
    }
    return `${up.join(' ')} ${down.join(' ')} Z`
  }

  const zeros = stages.map(() => 0)

  return (
    <>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full"
        role="img"
        aria-label="Two-sleeve glide path"
      >
        <path d={areaPath(equityTop, zeros)} className="fill-zinc-700" />
        <path d={areaPath(bondTop, equityTop)} className="fill-zinc-400" />
        <path
          d={areaPath(
            stages.map(() => 100),
            bondTop
          )}
          className="fill-zinc-200"
        />
        {stages.map((s, i) => (
          <text
            key={s.yearsToGoal}
            x={xAt(i)}
            y={H - 8}
            textAnchor={i === 0 ? 'start' : i === stages.length - 1 ? 'end' : 'middle'}
            className="fill-zinc-400 text-[9px]"
          >
            {s.yearsToGoal}
          </text>
        ))}
      </svg>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-serif text-[12px] text-zinc-500">
        <Swatch className="bg-zinc-700" label="Equity" />
        <Swatch className="bg-zinc-400" label="Bond (IG / Treasury)" />
        <Swatch className="bg-zinc-200" label="Cash & short-duration" />
      </div>
    </>
  )
}

// ---------------------------------------------------------------------------
// Figure 3 — Required vs affordable contribution bars + feasibility index.
// ---------------------------------------------------------------------------

function FeasibilityFigure() {
  const { requiredLevel, requiredGrowing, requiredInclDebenture, affordable } =
    EDUCATION_FEASIBILITY
  const bars = [
    { label: 'Required, level annuity-due', value: requiredLevel, className: 'bg-zinc-800' },
    { label: 'Required, growing at 3%', value: requiredGrowing, className: 'bg-zinc-500' },
    {
      label: 'Required, incl. debenture drag',
      value: requiredInclDebenture,
      className: 'bg-zinc-400',
    },
    { label: 'Illustrative affordable', value: affordable, className: 'bg-zinc-300' },
  ]
  const max = Math.max(...bars.map((b) => b.value))

  return (
    <div className="space-y-3.5">
      {bars.map((bar) => (
        <div key={bar.label}>
          <div className="flex items-baseline justify-between font-serif text-[13px]">
            <span className="text-zinc-600">{bar.label}</span>
            <span className="font-semibold tabular-nums text-zinc-900">{fmtK(bar.value)}/yr</span>
          </div>
          <div className="mt-1 h-2 overflow-hidden rounded-full bg-zinc-100">
            <div
              className={cn('h-full rounded-full', bar.className)}
              style={{ width: `${(bar.value / max) * 100}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Figure 4 — Glide-path Monte Carlo percentile fan (P10 / P50 / P90).
// ---------------------------------------------------------------------------

function MonteCarloFanFigure() {
  const points = EDUCATION_HONEST_PATHS
  const W = 520
  const H = 200
  const padT = 12
  const padB = 24
  const plotH = H - padT - padB
  const max = Math.max(...points.map((p) => p.p90))
  const xAt = (i: number) => (i / (points.length - 1)) * W
  const yAt = (v: number) => padT + plotH - (v / max) * plotH

  const line = (key: 'p10' | 'p50' | 'p90') =>
    points
      .map((p, i) => `${i === 0 ? 'M' : 'L'}${xAt(i).toFixed(1)},${yAt(p[key]).toFixed(1)}`)
      .join(' ')

  const band = `${points
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xAt(i).toFixed(1)},${yAt(p.p90).toFixed(1)}`)
    .join(' ')} ${[...points]
    .reverse()
    .map((p, i) => `L${xAt(points.length - 1 - i).toFixed(1)},${yAt(p.p10).toFixed(1)}`)
    .join(' ')} Z`

  const labelYears = new Set([2026, 2038, 2042, 2045])

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="w-full"
      role="img"
      aria-label="Monte Carlo wealth-path fan"
    >
      <path d={band} className="fill-zinc-200" />
      <path d={line('p90')} className="stroke-zinc-400" fill="none" strokeWidth={1.2} />
      <path d={line('p10')} className="stroke-zinc-400" fill="none" strokeWidth={1.2} />
      <path d={line('p50')} className="stroke-zinc-900" fill="none" strokeWidth={2} />
      {points.map((p, i) =>
        labelYears.has(p.year) ? (
          <text
            key={p.year}
            x={xAt(i)}
            y={H - 8}
            textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}
            className="fill-zinc-400 text-[9px]"
          >
            {`'${String(p.year).slice(2)}`}
          </text>
        ) : null
      )}
    </svg>
  )
}

// ---------------------------------------------------------------------------
// Figure 5 — Funded-ratio guardrail band (±20% trigger zones).
// ---------------------------------------------------------------------------

const GUARDRAIL_FR = [0.84, 0.8, 0.74, 0.71, 0.78, 0.86, 0.9, 0.95, 1.02, 0.99]
const FR_CENTER = 0.84
const FR_BAND = 0.2

function GuardrailFigure() {
  const W = 520
  const H = 200
  const padT = 12
  const padB = 24
  const plotH = H - padT - padB
  const lo = FR_CENTER * (1 - FR_BAND)
  const hi = FR_CENTER * (1 + FR_BAND)
  const domainHi = 1.1
  const domainLo = 0.6
  const yAt = (v: number) => padT + plotH - ((v - domainLo) / (domainHi - domainLo)) * plotH
  const xAt = (i: number) => (i / (GUARDRAIL_FR.length - 1)) * W

  const frLine = GUARDRAIL_FR.map(
    (v, i) => `${i === 0 ? 'M' : 'L'}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`
  ).join(' ')

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="w-full"
      role="img"
      aria-label="Funded-ratio guardrails"
    >
      <rect x={0} y={yAt(hi)} width={W} height={yAt(lo) - yAt(hi)} className="fill-zinc-100" />
      <line
        x1={0}
        y1={yAt(hi)}
        x2={W}
        y2={yAt(hi)}
        className="stroke-zinc-300"
        strokeWidth={1}
        strokeDasharray="3 3"
      />
      <line
        x1={0}
        y1={yAt(lo)}
        x2={W}
        y2={yAt(lo)}
        className="stroke-zinc-300"
        strokeWidth={1}
        strokeDasharray="3 3"
      />
      <path d={frLine} className="stroke-zinc-900" fill="none" strokeWidth={2} />
      <text x={6} y={yAt(hi) - 5} className="fill-zinc-400 text-[9px]">
        de-risk above upper guardrail
      </text>
      <text x={6} y={yAt(lo) + 12} className="fill-zinc-400 text-[9px]">
        raise contribution below lower guardrail
      </text>
    </svg>
  )
}

// ---------------------------------------------------------------------------
// Tables.
// ---------------------------------------------------------------------------

function GlideScheduleTable() {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] border-collapse font-serif text-[13px]">
        <thead>
          <tr className="border-b border-zinc-300 text-left text-zinc-500">
            <th className="py-2 pr-3 font-semibold">Years to goal</th>
            <th className="py-2 pr-3 text-right font-semibold">Equity</th>
            <th className="py-2 pr-3 text-right font-semibold">Bond</th>
            <th className="py-2 pr-3 text-right font-semibold">Cash</th>
            <th className="py-2 pr-3 font-semibold">Stage μ</th>
            <th className="py-2 text-right font-semibold">Engine μ / σ</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {EDUCATION_GLIDE_PATH.map((stage) => (
            <tr key={stage.yearsToGoal}>
              <td className="py-2 pr-3 font-medium tabular-nums text-zinc-800">
                {stage.yearsToGoal}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-600">{stage.equity}%</td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-600">{stage.bond}%</td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-600">{stage.cash}%</td>
              <td className="py-2 pr-3 tabular-nums text-zinc-600">{stage.mu}</td>
              <td className="py-2 text-right tabular-nums text-zinc-800">
                {pctSmart(stage.engineMu)} / {pctSmart(stage.engineSigma)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const LADDER_NOTES: Record<number, string> = {
  2026: 'Child A enters Reception 1 (incl. HK$15k entry fee)',
  2029: 'Child B enters R1 → double HKIS',
  2038: 'Child A G12 (final naive-bullet year)',
  2039: 'Child A university begins (post-bullet)',
  2041: 'Child B G12; Child A university',
  2042: 'Peak — both children in university',
  2045: 'Child B final university year',
}

function CashflowLadderTable() {
  const years = Object.keys(EDUCATION_BASE_LIABILITY)
    .map(Number)
    .sort((a, b) => a - b)

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[480px] border-collapse font-serif text-[13px]">
        <thead>
          <tr className="border-b border-zinc-300 text-left text-zinc-500">
            <th className="py-2 pr-3 font-semibold">Year</th>
            <th className="py-2 pr-3 text-right font-semibold">Nominal outflow</th>
            <th className="py-2 font-semibold">Note</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {years.map((year) => {
            const isPeak = year === EDUCATION_HONEST.peakYear
            return (
              <tr key={year} className={isPeak ? 'bg-zinc-50 font-semibold text-zinc-900' : ''}>
                <td className="py-1.5 pr-3 tabular-nums text-zinc-700">{year}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums text-zinc-800">
                  {EDUCATION_BASE_LIABILITY[year].toLocaleString('en-US')}
                </td>
                <td className="py-1.5 text-[12px] text-zinc-500">{LADDER_NOTES[year] ?? ''}</td>
              </tr>
            )
          })}
          <tr className="border-t border-zinc-300 font-semibold text-zinc-950">
            <td className="py-2 pr-3">Total</td>
            <td className="py-2 pr-3 text-right tabular-nums">
              {EDUCATION_HONEST.realNominalLiability.toLocaleString('en-US')}
            </td>
            <td className="py-2 text-[12px] font-normal text-zinc-500">nominal, excl. debenture</td>
          </tr>
        </tbody>
      </table>
    </div>
  )
}

function DiscountSensitivityTable() {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse font-serif text-[13px]">
        <thead>
          <tr className="border-b border-zinc-300 text-left text-zinc-500">
            <th className="py-2 pr-3 font-semibold">Scenario</th>
            <th className="py-2 pr-3 text-right font-semibold">Nominal total</th>
            <th className="py-2 pr-3 text-right font-semibold">PV @ 4.5% → FR</th>
            <th className="py-2 pr-3 text-right font-semibold">PV @ 3.0% → FR</th>
            <th className="py-2 text-right font-semibold">PV @ 2.0% → FR</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {EDUCATION_DISCOUNT_SENSITIVITY.map((row) => (
            <tr key={row.scenario}>
              <td className="py-2 pr-3 font-medium text-zinc-800">{row.scenario}</td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-600">
                {fmtM(row.nominal)}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-800">
                {fmtM(row.pv45)} → <span className="font-semibold">{pct1(row.fr45)}</span>
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-600">
                {fmtM(row.pv30)} → {pct1(row.fr30)}
              </td>
              <td className="py-2 text-right tabular-nums text-zinc-600">
                {fmtM(row.pv20)} → {pct1(row.fr20)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function StochasticTable() {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] border-collapse font-serif text-[13px]">
        <thead>
          <tr className="border-b border-zinc-300 text-left text-zinc-500">
            <th className="py-2 pr-3 font-semibold">Contribution (2026–2038)</th>
            <th className="py-2 pr-3 text-right font-semibold">
              <KatexInline tex="P_{\text{succ}}" />
            </th>
            <th className="py-2 pr-3 text-right font-semibold">Mean GC</th>
            <th className="py-2 text-right font-semibold">GC 10th pctile</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {EDUCATION_STOCHASTIC.map((row) => (
            <tr key={row.contribution}>
              <td className="py-2 pr-3 tabular-nums text-zinc-800">
                {fmtK(row.contribution)}/yr{' '}
                <span className="text-[12px] text-zinc-400">— {row.note}</span>
              </td>
              <td className="py-2 pr-3 text-right font-semibold tabular-nums text-zinc-900">
                {pct1(row.pSucc)}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-zinc-600">
                {pct1(row.gcMean)}
              </td>
              <td className="py-2 text-right tabular-nums text-zinc-600">{pct1(row.gcP10)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ContrastTable() {
  const rows: [string, string, string][] = [
    [
      'Liability model',
      'One 2038 bullet (horizon truncated)',
      'Dated ladder, 2026–2045, per-component escalation',
    ],
    [
      'Nominal target',
      `${fmtM(EDUCATION_NAIVE.target)} (too low; FV at 2038)`,
      `${fmtM(EDUCATION_HONEST.realNominalLiability)} real (HK$23.1M elite)`,
    ],
    ['Discounting', 'Constant 4.5%', 'Horizon / liability-matched; range reported'],
    [
      'Funded ratio',
      pct1(EDUCATION_NAIVE.fundedRatio),
      `${pct1(EDUCATION_HONEST.honestFundedRatio)} (74.4% incl. debenture; 53–71% conservative/elite)`,
    ],
    [
      'Required saving',
      `≈${fmtK(EDUCATION_NAIVE.requiredAnnual)}/yr`,
      `≈${fmtK(EDUCATION_FEASIBILITY.requiredLevel)}/yr level (≈${fmtK(EDUCATION_FEASIBILITY.requiredGrowing)} growing; ≈${fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)} incl. debenture)`,
    ],
    [
      'Debenture',
      `${fmtM(EDUCATION_DEBENTURE.face)} consumed`,
      `${fmtM(EDUCATION_DEBENTURE.opportunityCost)} opportunity cost only`,
    ],
    [
      'Peak-year liquidity',
      'Invisible',
      `${fmtM(EDUCATION_HONEST.peakOutflowBase)} in ${EDUCATION_HONEST.peakYear} (HK$3.32M elite)`,
    ],
    [
      'Uncertainty',
      'None',
      `P_succ ≈${pct0(EDUCATION_HONEST.successAtRequired)} @184k (${pct0(EDUCATION_HONEST.successMinusOnePoint)} if −1pp); 90% needs ≈${fmtK(EDUCATION_HONEST.contributionFor90)}`,
    ],
    ['Governance', 'None', 'Funded-ratio guardrails (feedback controller)'],
  ]

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse font-serif text-[13px]">
        <thead>
          <tr className="border-b border-zinc-300 text-left text-zinc-500">
            <th className="py-2 pr-3 font-semibold">Dimension</th>
            <th className="py-2 pr-3 font-semibold">Naive single-bullet DCF</th>
            <th className="py-2 font-semibold">Proposed methodology (base case)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100 align-top">
          {rows.map(([dim, naive, proposed]) => (
            <tr key={dim}>
              <td className="py-2 pr-3 font-medium text-zinc-800">{dim}</td>
              <td className="py-2 pr-3 text-zinc-500">{naive}</td>
              <td className="py-2 text-zinc-700">{proposed}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ---------------------------------------------------------------------------
// References (APA 7th, hanging indent).
// ---------------------------------------------------------------------------

function ReferenceItem({ reference }: { reference: AcademicReference }) {
  return (
    <li className="pl-7 -indent-7 font-serif text-[14px] leading-[1.6] text-zinc-700">
      {reference.authors} ({reference.year}). {reference.title}. <em>{reference.source}</em>
      {reference.detail ? reference.detail : ''}
    </li>
  )
}

// ---------------------------------------------------------------------------
// Multi-currency sleeves (read alongside §4.2).
// ---------------------------------------------------------------------------

function SleeveTable() {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] border-collapse font-serif text-[13px]">
        <thead>
          <tr className="border-b border-zinc-300 text-left text-zinc-500">
            <th className="py-2 pr-3 font-semibold">Sleeve</th>
            <th className="py-2 pr-3 font-semibold">Currency · window</th>
            <th className="py-2 font-semibold">Posture</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100 align-top">
          {EDUCATION_SLEEVES.map((sleeve) => (
            <tr key={sleeve.id}>
              <td className="py-2 pr-3 font-medium text-zinc-800">
                {sleeve.id} — {sleeve.name}
              </td>
              <td className="py-2 pr-3 tabular-nums text-zinc-600">
                {sleeve.currency} · {sleeve.window}
              </td>
              <td className="py-2 text-zinc-600">
                {sleeve.posture}
                <span className="mt-0.5 block text-[12px] text-zinc-400">{sleeve.note}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Paper body.
// ---------------------------------------------------------------------------

export function EducationMethodology() {
  return (
    <div className="font-serif">
      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="1" title="Introduction" id="introduction" />
      <P>
        Funding a child&rsquo;s education is among the largest and least deferrable financial
        liabilities a household will face. Unlike retirement, where the spending date is somewhat
        elastic and consumption can flex, an enrollment date is fixed: tuition is due on a calendar,
        in a specific currency, whether or not the funding portfolio has cooperated. For an
        internationally mobile family the problem is harder still, because the liability is
        denominated in several currencies, spans more than a decade, and escalates at an
        education-specific inflation rate that has historically exceeded both headline CPI and the
        expected return of a conservative portfolio.
      </P>
      <P>
        Despite these features, the tooling most households (and many planning products) bring to
        the problem is a single-bullet discounted-cash-flow (DCF) model: estimate a future total
        cost at some horizon date, discount it at a constant assumed return, and compare the result
        to current earmarked assets to produce a <em>funded ratio</em>. This paper takes as its
        point of departure a concrete defect in exactly such a model and uses it to motivate a more
        defensible methodology. The triggering case is a Hong Kong household funding two children:
        Hong Kong International School (HKIS) K-12 paid in HKD, plus a US university pool paid in
        USD. The demo engine compresses the goal into a single {fmtM(EDUCATION_NAIVE.target)} lump
        sum due in {EDUCATION_NAIVE.bulletYear}, takes education-cost inflation at roughly 5% per
        year, and has the family earmark approximately {fmtM(EDUCATION_HONEST.earmarked)}. The
        existing model exhibits five defects:
      </P>
      <ol className="mt-4 space-y-3 font-serif text-[16px] leading-[1.72] text-zinc-700">
        <li className="pl-6 -indent-6">
          <strong>1. Single-bullet collapse and horizon truncation.</strong> It discounts one 2038
          lump sum, folding K-12, university, the school debenture, and a contingency margin into a
          single date. This mis-dates every component and, more seriously,{' '}
          <em>truncates the horizon</em>: with the second child&rsquo;s university running to 2045,
          the most expensive flows fall <em>after</em> the 2038 bullet and are effectively omitted
          from the target.
        </li>
        <li className="pl-6 -indent-6">
          <strong>2. Constant (μ, σ).</strong> It applies a single 4.5% expected return and 5.5%
          volatility to the entire pool for the entire horizon, ignoring that a 15-year-out
          university sleeve and a near-withdrawal K-12 sleeve have very different appropriate risk
          postures.
        </li>
        <li className="pl-6 -indent-6">
          <strong>3. Units inconsistency.</strong> It displays a future-value composition alongside
          a present-value funded ratio on one card, mixing today&rsquo;s dollars with future
          dollars.
        </li>
        <li className="pl-6 -indent-6">
          <strong>4. Debenture mistreatment.</strong> It books the refundable HKIS debenture (
          {fmtM(EDUCATION_DEBENTURE.face)}) as a consumed cost, when it is economically a
          restricted, refundable deposit redeemable at par; its only true cost is the opportunity
          cost of locked-up capital.
        </li>
        <li className="pl-6 -indent-6">
          <strong>5. Discounting-only.</strong> It relies entirely on discounting, with no model of
          household income, savings capacity, or feasibility, so it can tell the family what is{' '}
          <em>required</em> but never whether it is <em>affordable</em>.
        </li>
      </ol>
      <P>
        The visible symptom of these defects is a reassuring &ldquo;
        {pct0(EDUCATION_NAIVE.fundedRatio)} funded&rdquo; headline. We show this figure is largely
        an artifact of truncating and mis-dating the liability stream, and that a correctly dated,
        full-horizon, liability-matched valuation produces a materially lower funded ratio, a higher
        and later-peaking liability, and a materially higher required-contribution estimate. Our
        contribution is not a new theorem but an <em>integration</em>: we assemble established
        results from goals-based wealth management (GBWM), liability-driven investing (LDI),
        lifecycle finance, and stochastic planning into a single, internally consistent methodology
        for the household education goal, and we are explicit about its assumptions and limits.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="2" title="Related work and theory" id="related-work" />

      <SubHeading n="2.1" title="Lifecycle and goals-based wealth management" />
      <P>
        The modern theory of household portfolio choice begins with the lifecycle-investing program
        of Merton (1969, 1971), who established that an investor&rsquo;s allocation should reflect
        horizon, risk aversion, and the structure of future liabilities rather than a single static
        risk preference. Mean-variance optimisation (Markowitz, 1952) supplies the
        efficient-frontier machinery, but its single-period framing is a poor fit for a household
        with several dated goals. Behavioral portfolio theory (Shefrin &amp; Statman, 2000) models
        investors as holding distinct mental accounts, each with its own goal and risk attitude;
        Chhabra (2005) operationalises this as a wealth-allocation framework with a
        floor-plus-ceiling logic. Das et al. (2010) reconcile mental accounting with mean-variance
        efficiency, proving that a portfolio assembled from goal sub-portfolios can lie on the{' '}
        <em>aggregate</em> efficient frontier — the theoretical license for the multi-sleeve
        architecture we adopt. GBWM builds on this foundation, modeling each goal as a dated
        liability with its own funding status (Brunel, 2015).
      </P>

      <SubHeading n="2.2" title="Liability-driven investing, ALM, and immunization" />
      <P>
        If the goal is a liability, the natural valuation discipline is the one actuaries and
        pension managers use. Redington (1952) introduced immunization — matching the duration of
        assets to liabilities. Sharpe and Tint (1990) generalised mean-variance optimisation to a{' '}
        <em>surplus</em> framework, formally importing the liability into the objective function;
        Leibowitz et al. (1992) extended surplus management with explicit shortfall constraints. For
        near-term, near-certain liabilities the robust approach is to cash-flow match with
        held-to-maturity instruments; for longer liabilities, duration matching with a rolling
        ladder suffices until each flow crosses into the near-term window (Fong &amp; Vasicek, 1984;
        Society of Actuaries, 2019). The funded ratio — assets divided by the present value of the
        liability stream — is the LDI status metric our method reports in place of the naive
        single-bullet ratio.
      </P>

      <SubHeading n="2.3" title="Discount-rate theory" />
      <P>
        What rate should discount a funding liability? The <em>opportunity-cost</em> view discounts
        at the expected return of the funding portfolio (Pfau &amp; Kitces, 2014); the{' '}
        <em>liability-matching</em> view discounts at the yield of the assets that would defease the
        liability — close to a real risk-free rate for a near-certain, inflation-linked tuition
        stream (Mindlin, 2009). The two can differ by several hundred basis points; we treat the
        choice as an explicit modeling decision and report a range. A subtle consequence is that
        when the discount rate equals the expected return, expected growth contributes{' '}
        <em>nothing</em> to the present-value funded ratio — the goal is then mathematically
        contribution-funded, not growth-funded.
      </P>

      <SubHeading n="2.4" title="Shortfall, safety-first, and Monte Carlo" />
      <P>
        Because no portfolio guarantees its expected return, the funded ratio is itself a random
        variable. Roy (1952) formalised <em>safety-first</em>: minimise the probability that wealth
        falls below a disaster threshold; Telser (1955) recast this as maximising expected return
        subject to a ceiling on shortfall probability. Modern planning operationalises shortfall via
        Monte Carlo simulation, reporting a success probability (Bengen, 1994; Pfau &amp; Kitces,
        2014). Because a binary metric is information-poor, Frank and Blanchett (2010) and Blanchett
        and Kaplan (2013) advocate magnitude-aware measures; we adopt both a success probability and
        a goal-completion ratio.
      </P>

      <SubHeading n="2.5" title="Glide paths and sequence risk" />
      <P>
        Target-date and 529 products de-risk along a glide path. The literature is genuinely
        contested: Arnott et al. (2013) and Estrada (2014) document the &ldquo;glidepath
        illusion,&rdquo; while Pfau and Kitces (2014) show a <em>rising</em> equity glide can reduce
        retirement shortfall risk. For an education goal the balance tilts toward de-risking,
        because sequence-of-returns risk is more acute than in retirement: the enrollment date is
        non-deferrable, so a late drawdown cannot be waited out. We adopt a years-to-goal glide for
        each sleeve, informed by but not slavishly following the single-track 529 template.
      </P>

      <SubHeading n="2.6" title="Human capital, protection, and behavior" />
      <P>
        A savings-rate-only model ignores the household&rsquo;s largest asset and its largest risk.
        Ibbotson and Chen (2006) treat the earner&rsquo;s future income as a bond-like asset whose
        loss — death or disability — is the single most catastrophic and most insurable threat to
        the goal. Goal-protection via term life insurance sized by DIME or human-life-value methods
        is therefore part of the funding plan. Behavioral scaffolding such as Guyton–Klinger (2006)
        decision rules addresses the gap between a plan on paper and contributions actually made,
        while DeGennaro (2003) and Zhu et al. (2024) caution that vehicle choice, fees, and
        cross-border tax traps can erode returns by more than the modeling precision we are chasing.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="3" title="Problem formulation" id="problem" />
      <P>
        We model the goal over an annual grid <KatexInline tex="t = 0, 1, \dots, T" />, with{' '}
        <KatexInline tex="t=0 \equiv 2026" /> and <KatexInline tex="T \equiv 2045" /> (so{' '}
        <KatexInline tex="T=19" />
        ). The horizon runs to 2045 — the final year of the younger child&rsquo;s university — and
        is <em>not</em> truncated at the 2038 graduation of the elder child. Education components
        are indexed by <KatexInline tex="k \in K" />; each component is active over a set of dates{' '}
        <KatexInline tex="T_k" />. Let <KatexInline tex="\ell_{k,0}" /> denote the <em>real</em>{' '}
        base-year annual cost of component <KatexInline tex="k" /> and <KatexInline tex="g_k" /> its
        education-specific escalator (baseline <KatexInline tex="g_{\text{HKIS}}=0.04" />,{' '}
        <KatexInline tex="g_{\text{uni}}=0.05" />
        ). The household holds earmarked assets <KatexInline tex="A_0" /> today and contributes{' '}
        <KatexInline tex="C_t" /> per year (an annuity-due). Asset returns are driven by a
        glide-path weight vector <KatexInline tex="w(t)" /> with joint moments{' '}
        <KatexInline tex="(\mu, \Sigma)" />.
      </P>
      <P>
        The liability is genuinely multi-currency: HKIS K-12 is paid in HKD and the US university
        pool in USD. Because the Hong Kong dollar is pegged to the US dollar within the 7.75–7.85
        currency board (Hong Kong Monetary Authority, 2026), USD assets naturally match both HKD and
        USD liabilities, and a peg break is treated as a low-probability, high-impact stress rather
        than a base case. The decision problem the household actually faces is a joint question:
        given a dated, escalating, multi-currency liability stream and a set of earmarked assets,
        (a) what is the funded status today, (b) what allocation best matches the liabilities, (c)
        what contribution closes the gap and is it affordable, and (d) with what probability will
        every payment be met? The naive single-bullet DCF answers a distorted version of (a) and is
        silent on (b)–(d).
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="4" title="Methodology" id="methodology" />

      <SubHeading n="4.1" title="The liability cash-flow ladder, present value, and funded ratio" />
      <P>
        We replace the single bullet with a <em>liability ladder</em>: each year&rsquo;s nominal
        outflow is constructed component by component and discounted at its own horizon. The nominal
        liability in year <KatexInline tex="t" /> and its present value are
      </P>
      <Equation
        tex="L_t = \sum_{k \in K} \ell_{k,0}\,(1+g_k)^{t}\,\mathbf{1}\!\left[t \in T_k\right]"
        label="(1)"
      />
      <Equation tex="PV_0(L) = \sum_{t=0}^{T} \frac{L_t}{(1+r_d)^{t}}" label="(2)" />
      <P>
        where <KatexInline tex="r_d" /> may be a single rate or a horizon-dependent rate equal to
        the yield of the bond-ladder instrument that defeases the flow at <KatexInline tex="t" />.
        The funded ratio and surplus follow immediately, in the Sharpe–Tint (1990) surplus framing,
        and the liability-aware allocation objective maximises a risk-adjusted surplus:
      </P>
      <Equation tex="FR_0 = \frac{A_0}{PV_0(L)}, \qquad S_0 = A_0 - PV_0(L)" label="(3)" />
      <Equation
        tex="\max_{w}\; \mathbb{E}[Z] - \frac{\lambda}{2}\,\mathrm{Var}(Z), \qquad Z = R_A - k\,\frac{L_0}{A_0}\,R_L"
        label="(4)"
      />
      <P>
        Two corrections to the naive display are mandatory. First, the funded ratio and the
        composition must be reported in the same units — today&rsquo;s dollars. Second, the HKIS
        debenture is not a consumption cost; it is a restricted, par-refundable deposit, so only its
        opportunity cost enters the plan:
      </P>
      <Equation
        tex="\text{Cost}^{\text{deb}}_0 = D - \frac{D}{(1+r_d)^{\,t_{\text{redeem}}}}"
        label="(5)"
      />

      <SubHeading n="4.2" title="Asset allocation: two-sleeve, years-to-goal glide path" />
      <P>
        The single (4.5%, 5.5%) pair is replaced by a time-varying, goal-segmented glide path. We
        ring-fence two sleeves, each glided independently against its own horizon — licensed by the
        aggregate-efficiency result of Das et al. (2010). Sleeve A (HKIS K-12, HKD) is already
        partly in withdrawal and sits far down its glide today; Sleeve B (US university, USD)
        remains equity-heavy now and de-risks later. The glide schedule, derived from J.P.
        Morgan&rsquo;s 2026 long-term capital-market assumptions and Vanguard&rsquo;s March 2026
        capital-markets model, is given in Table 1; the corresponding sleeve definitions are in
        Table 2.
      </P>
      <TableCaption
        n={1}
        caption="Years-to-goal glide schedule. Houses diverge on US equity by ≈2pp, so each stage μ is reported as a range; the engine μ/σ are the seeded Monte Carlo inputs."
      />
      <GlideScheduleTable />
      <Figure
        n={2}
        caption={
          <>
            Two-sleeve glide path. Equity is shed and bond/cash accumulated as the spending peak
            approaches; the single 4.5%/5.5% assumption corresponds only to the mid/near-goal stage,
            badly understating the early growth engine of Sleeve B.
          </>
        }
      >
        <GlidePathFigure />
      </Figure>
      <TableCaption n={2} caption="Two ring-fenced, currency-matched sleeves (Das et al., 2010)." />
      <SleeveTable />
      <P>
        Near-term flows (0–5 years) are cash-flow matched with held-to-maturity bonds and bills, not
        bond funds, to remove reinvestment and mark-to-market risk on payments that cannot be
        deferred; later university flows are duration matched with a ladder that rolls down into
        cash-flow matching as each tranche crosses the five-year boundary. Equities are the primary
        long-run hedge against ≈4–5% education inflation, with TIPS and index-linked gilts hedging
        near and mid unexpected inflation.
      </P>

      <SubHeading n="4.3" title="Savings feasibility: required versus affordable" />
      <P>
        Discounting answers what is <em>required</em>; it cannot tell the family what is{' '}
        <em>affordable</em>. Let the funding gap be <KatexInline tex="G = PV_0(L) - A_0" />. The
        level contribution required to close it, as an annuity-due over <KatexInline tex="N" />{' '}
        years, and the decision-relevant feasibility index are
      </P>
      <Equation
        tex="C_{\text{req}} = \frac{G}{\ddot{a}_{N|r}}, \qquad \ddot{a}_{N|r} = (1+r)\,\frac{1-(1+r)^{-N}}{r}"
        label="(6)"
      />
      <Equation
        tex="\varphi = \frac{C_{\text{aff}}}{C_{\text{req}}}, \qquad C_{\text{aff}} = \text{income} - \text{non-education outflows}"
        label="(7)"
      />
      <P>
        where <KatexInline tex="\varphi \geq 1" /> indicates feasibility. A growing annuity-due
        stepping up with income lowers the initial contribution, and the real-versus-nominal
        distinction must be stated, since a level nominal contribution loses purchasing power
        against 4–5% education inflation. Figure 3 contrasts the required and affordable
        contributions for the worked example.
      </P>
      <Figure
        n={3}
        caption={
          <>
            Required versus affordable annual contribution. The base-case level requirement of{' '}
            {fmtK(EDUCATION_FEASIBILITY.requiredLevel)}/yr sits below an illustrative affordable
            capacity of {fmtK(EDUCATION_FEASIBILITY.affordable)}/yr (φ ≈{' '}
            {EDUCATION_FEASIBILITY.phi.toFixed(2)}), but funding the debenture drag pushes the
            requirement to {fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)}/yr, at which point φ
            falls to {EDUCATION_FEASIBILITY.phiDebenture.toFixed(2)} — infeasible at that saving
            rate.
          </>
        }
      >
        <FeasibilityFigure />
      </Figure>

      <SubHeading n="4.4" title="Stochastic engine: glide-path-conditioned Monte Carlo" />
      <P>
        The funded ratio is a point on a distribution; we simulate that distribution. For each path{' '}
        <KatexInline tex="j" /> and year <KatexInline tex="t" />, wealth evolves as a no-borrow
        process in which the asset weights <KatexInline tex="w(t)" /> follow the §4.2 glide path:
      </P>
      <Equation
        tex="W^{(j)}_{t+1} = \bigl(W^{(j)}_t + C_t - L^{(j)}_t\bigr)\bigl(1 + w(t)^{\top} r^{(j)}_{t+1}\bigr)"
        label="(8)"
      />
      <P>
        We report two outcome metrics — a success probability and a magnitude-aware goal-completion
        ratio — and impose a safety-first constraint:
      </P>
      <Equation
        tex="P_{\text{succ}} = \frac{1}{M}\sum_{j=1}^{M}\mathbf{1}\!\left[\min_{t}\bigl(W^{(j)}_t + C_t - L^{(j)}_t\bigr) \geq 0\right]"
        label="(9)"
      />
      <Equation
        tex="GC = \frac{1}{M}\sum_{j=1}^{M}\frac{\sum_t \text{paid}^{(j)}_t}{\sum_t L^{(j)}_t}, \qquad H \leq \mu_P - z_\alpha\,\sigma_P"
        label="(10)"
      />
      <P>
        The success probability is the fraction of paths in which no payment is ever missed; the
        goal-completion ratio is the average fraction of total liabilities funded across paths,
        following the magnitude-aware critique of Frank and Blanchett (2010). The safety-first
        criterion (Roy, 1952; Telser, 1955) links the disaster threshold, the portfolio&rsquo;s mean
        and standard deviation, and the tolerated shortfall probability through the normal quantile{' '}
        <KatexInline tex="z_\alpha" />.
      </P>

      <SubHeading n="4.5" title="Dynamic adjustment: funded-ratio guardrails" />
      <P>
        Funding is not a one-time calculation. Each year we recompute the funded ratio on the{' '}
        <em>remaining</em> liabilities and apply Guyton–Klinger (2006)-style guardrails:
      </P>
      <Equation
        tex="FR_t = \frac{W_t}{PV_t\!\left(L_{\geq t}\right)}, \qquad [FR_{\text{low}},\; FR_{\text{high}}]"
        label="(11)"
      />
      <P>
        If <KatexInline tex="FR_t" /> falls below the lower guardrail the household raises
        contributions; within the band only a cost-of-living adjustment applies; above the upper
        guardrail it may de-risk the glide path or reduce contributions. Representative parameters
        are triggers at ±20% of the initial funded position and adjustments of ±10%. The guardrail
        converts a static plan into a feedback controller (Figure 5), absorbing return and inflation
        surprises through small, pre-committed course corrections rather than late, large ones.
      </P>

      <SubHeading n="4.6" title="Beyond the savings rate" />
      <P>
        A complete plan covers four layers, only the first of which the naive model touches.{' '}
        <strong>Capacity</strong>: human capital justifies an equity tilt early, and because one can
        borrow for college but not for retirement, the education goal must be sequenced against
        retirement, not funded blindly ahead of it. <strong>Risk and robustness</strong>: education
        inflation has a fat right tail — top-tier institutions have raised fees 8–15% in some years
        — so the cost target should be modeled as a stress distribution, not a point.{' '}
        <strong>Protection and liquidity</strong>: term life insurance sized by DIME or
        human-life-value methods ensures the goal is funded even if the earner dies or is disabled —
        the single largest gap in a savings-rate-only model.{' '}
        <strong>Execution and governance</strong>: Hong Kong offers no 529 analogue and no
        capital-gains tax, so the dominant execution lever is fee minimisation, with the regulator
        cautioning specifically against high-fee investment-linked assurance schemes.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="5" title="Worked example: the Hong Kong family" id="worked-example" />
      <P>
        We apply both approaches to the running case using real, primary-sourced cost anchors. Every
        monetary figure is computed deterministically by the companion script{' '}
        <code className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-[12px] text-zinc-700">
          worked_example_cashflows.py
        </code>{' '}
        and the stochastic figures by{' '}
        <code className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-[12px] text-zinc-700">
          monte_carlo_engine.py
        </code>{' '}
        (Python standard library only); both reproduce exactly under independent recomputation. The
        scenario is illustrative: a two-child family with a three-year sibling gap, both attending
        HKIS K-12 then a US university, with HKIS cost inflation at 4%/yr and university at 5%/yr.
      </P>

      <SubHeading n="5.1" title="The real liability schedule and cost anchors" />
      <P>
        The liability is built bottom-up from HKIS&rsquo;s official 2026-27 fee schedule (Hong Kong
        International School, 2026), escalated by component-specific inflation, plus a US university
        pool anchored to College Board (2025) cost data (average cost of attendance US$65,470 ×
        7.8). Child A enters Reception 1 in 2026 and graduates G12 in 2038, then attends US
        university 2039–2042; Child B, three years behind, attends university 2042–2045. The full
        horizon therefore runs 2026–2045, not truncated at the elder child&rsquo;s 2038 graduation.
      </P>

      <SubHeading n="5.2" title="The naive single-bullet baseline (and the 94% artifact)" />
      <P>
        The demo engine collapses the entire goal into one 2038 bullet equal to{' '}
        {fmtM(EDUCATION_NAIVE.target)} and discounts it at a constant 4.5%:
      </P>
      <Equation
        tex="PV^{\text{naive}}_0 = \frac{17.4}{(1.045)^{12}} \approx \text{HK\$10.26M}, \qquad FR^{\text{naive}}_0 = \frac{9.6}{10.26} \approx 93.6\%"
        label="(12)"
      />
      <P>
        Its required-savings companion is a sinking fund on the future-value shortfall, ≈{' '}
        {fmtK(EDUCATION_NAIVE.requiredAnnual)}/yr. With a {pct0(EDUCATION_NAIVE.fundedRatio)} funded
        ratio and a trivial required contribution, the engine has almost nothing to solve; its only
        advice degenerates to &ldquo;de-risk.&rdquo; This is the artifact we dismantle against the
        family&rsquo;s real cash flows.
      </P>

      <SubHeading n="5.3" title="The honest liability ladder (full 2026–2045 horizon)" />
      <P>
        Building the real per-year outflows for both children and discounting each at its own date
        gives, for the base case, a total nominal outflow of{' '}
        {fmtM(EDUCATION_HONEST.realNominalLiability)} over 2026–2045 (excluding the refundable
        debenture) and a present value at 4.5% of {fmtM(EDUCATION_HONEST.realPresentValue)}, so the
        funded ratio is {pct1(EDUCATION_HONEST.honestFundedRatio)}. Two structural facts are
        immediately visible and invisible to the bullet (Figure 1, Table 3): the largest flows all
        fall after 2038, and the peak single year is 2042, when both children are in university
        simultaneously.
      </P>
      <Figure
        n={1}
        caption={
          <>
            Annual nominal education outflow, 2026–2045 (base case, HKD; refundable debenture
            excluded). HKD K-12 (light), USD university (mid), and the {EDUCATION_HONEST.peakYear}{' '}
            peak (dark) when both children overlap in university. The four years 2039–2042 alone
            total ≈HK$7.07M — more than a third of the entire nominal liability, and every one lies
            beyond the naive 2038 bullet.
          </>
        }
      >
        <LiabilityLadderFigure />
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-serif text-[12px] text-zinc-500">
          <Swatch className="bg-zinc-300" label="HKD (K-12)" />
          <Swatch className="bg-zinc-500" label="USD (university)" />
          <Swatch className="bg-zinc-900" label={`Peak ${EDUCATION_HONEST.peakYear}`} />
        </div>
      </Figure>
      <TableCaption
        n={3}
        caption="The honest per-year nominal cash-flow ladder (base case, HKD), excluding the refundable debenture."
      />
      <CashflowLadderTable />

      <SubHeading n="5.4" title="Discount-rate sensitivity and the elite path" />
      <P>
        The funded ratio is not a fact but a function of the discounting stance and the university
        path. A lower (more conservative, more liability-matched) discount rate raises the present
        value of a near-certain, inflation-linked tuition stream and therefore lowers the funded
        ratio. The honest headline is thus not &ldquo;94% funded&rdquo; but roughly 84% in the base
        case (≈72% on an elite path) at the portfolio&rsquo;s expected return, falling into the
        mid-50s-to-low-70s under conservative liability-matched discounting (Table 4).
      </P>
      <TableCaption
        n={4}
        caption="Discount-rate sensitivity of the funded ratio across base and elite university paths."
      />
      <DiscountSensitivityTable />

      <SubHeading n="5.5" title="The debenture correction" />
      <P>
        Booking the {fmtM(EDUCATION_DEBENTURE.face)} debenture as a consumed cost double-counts.
        Modeled correctly — paid in 2026, refunded at par after a 15-year hold — its only economic
        cost is the opportunity cost of the locked, zero-interest capital, ≈{' '}
        {fmtM(EDUCATION_DEBENTURE.opportunityCost)}. Adding this real drag lifts the effective
        liability PV to {fmtM(EDUCATION_DEBENTURE.effectivePvBase)}, so the funded ratio including
        the debenture&rsquo;s opportunity cost is {pct1(EDUCATION_DEBENTURE.fundedRatioBase)} (base)
        or {pct1(EDUCATION_DEBENTURE.fundedRatioElite)} (elite) — more honest than either ignoring
        the debenture or charging its full principal.
      </P>

      <SubHeading n="5.6" title="Required versus affordable contributions" />
      <P>
        Under the base-case ladder at 4.5%, the funding gap is {fmtM(EDUCATION_FEASIBILITY.gap)}.
        Closing it with a level annuity-due over the 13-year pre-university build window requires ≈{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredLevel)}/yr — roughly 2.5× the demo&rsquo;s{' '}
        {fmtK(EDUCATION_NAIVE.requiredAnnual)}/yr — rising to ≈{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)}/yr once the debenture drag is funded and
        ≈ {fmtK(EDUCATION_FEASIBILITY.requiredElite)}/yr on the elite path. A growing annuity-due
        stepping up at 3% lowers the base-case initial contribution to ≈{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredGrowing)}/yr. At an illustrative affordable saving of{' '}
        {fmtK(EDUCATION_FEASIBILITY.affordable)}/yr the feasibility index is φ ≈{' '}
        {EDUCATION_FEASIBILITY.phi.toFixed(2)} (feasible but not trivially so) in the base case, but
        φ ≈ {EDUCATION_FEASIBILITY.phiDebenture.toFixed(2)} once the debenture is funded honestly —
        infeasible — against the naive model&rsquo;s false-comfort φ ≈{' '}
        {EDUCATION_FEASIBILITY.phiNaive.toFixed(1)}.
      </P>

      <SubHeading n="5.7" title="Peak-year liquidity stress" />
      <P>
        The single most important fact for this family is invisible to a bullet model: in 2042 both
        children are in university simultaneously while HKIS has fully tailed off, producing a
        single-year nominal outflow of ≈ {fmtM(EDUCATION_HONEST.peakOutflowBase)} (base) /{' '}
        {fmtM(EDUCATION_HONEST.peakOutflowElite)} (elite) — roughly 8–9× a typical early K-12 year.
        A funded-ratio headline says nothing about whether the family can write that cheque in that
        year; the binding constraint in 2042 is liquidity on a non-deferrable date, which is why the
        methodology carves explicit near-term liquidity and cash-flow-matches the imminent tranches.
      </P>

      <SubHeading n="5.8" title="Stochastic outcome (live engine)" />
      <P>
        The figures in Table 5 are computed output of the companion engine (seeded at 20,260,621,{' '}
        {EDUCATION_HONEST.monteCarloPaths.toLocaleString('en-US')} paths) and reproduce exactly
        under re-run. The engine implements the §4.4 recursion as a no-borrow wealth process, with
        returns drawn from the glide-path stage schedule and the whole liability ladder scaled by a
        per-path lognormal education-cost shock. A path succeeds only if every payment over
        2026–2045 is met in full. The percentile fan of the wealth path is shown in Figure 4.
      </P>
      <Figure
        n={4}
        caption={
          <>
            No-borrow wealth-path fan (P10 / P50 / P90) under the deterministically
            &ldquo;required&rdquo; {fmtK(EDUCATION_HONEST.requiredLevelContribution)}/yr
            contribution. The pool rises while contributing, then is drawn down through the
            2039–2045 university years — a drawdown the bullet chart hid. Only{' '}
            {pct0(EDUCATION_HONEST.successAtRequired)} of paths clear every bill.
          </>
        }
      >
        <MonteCarloFanFigure />
      </Figure>
      <TableCaption
        n={5}
        caption="Glide-path-conditioned Monte Carlo outcomes by contribution level (base-case ladder)."
      />
      <StochasticTable />
      <P>
        Three findings carry the section. First, the deterministically &ldquo;fully funded&rdquo;
        base plan succeeds only ≈{pct0(EDUCATION_HONEST.successAtRequired)} of the time — barely
        better than a coin flip — because the funded ratio is computed at the mean return while half
        the distribution lies below it, and a below-mean sequence on a non-deferrable, back-loaded
        liability cannot be recovered. Second, the goal-completion ratio is far more reassuring than
        the success probability (≈{pct0(EDUCATION_HONEST.goalCompletionMean)} mean even at{' '}
        {fmtK(EDUCATION_HONEST.requiredLevelContribution)}), because most failing paths miss only
        the final, most-discretionary university tranche. Third, sensitivity is steep: cutting the
        assumed expected return by one percentage point drops the success probability from{' '}
        {pct1(EDUCATION_HONEST.successAtRequired)} to {pct1(EDUCATION_HONEST.successMinusOnePoint)}.
        To buy 80% or 90% confidence, the contribution must rise to ≈{' '}
        {fmtK(EDUCATION_HONEST.contributionFor80)} or {fmtK(EDUCATION_HONEST.contributionFor90)} per
        year — roughly 6–8× the naive model&rsquo;s estimate.
      </P>

      <SubHeading n="5.9" title="Summary of the contrast" />
      <P>
        The two methods do not disagree at the margin; they disagree about whether the family has a
        problem (Table 6). The naive model says the goal is essentially solved; the honest model
        says it is feasible only with a contribution roughly 2.5–4× larger, that even that
        &ldquo;fully funded&rdquo; contribution clears every payment in only ≈
        {pct0(EDUCATION_HONEST.successAtRequired)} of simulated futures, and that it carries a
        concentrated liquidity stress in 2042 the family must plan for explicitly.
      </P>
      <TableCaption
        n={6}
        caption="Naive single-bullet DCF versus the proposed liability-driven methodology."
      />
      <ContrastTable />

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="6" title="Discussion" id="discussion" />

      <SubHeading n="6.1" title="What the contrast really shows" />
      <P>
        The gap between &ldquo;94% funded&rdquo; and &ldquo;≈84% funded&rdquo; is not a difference
        of opinion about markets; it is the difference between a correctly and an incorrectly{' '}
        <em>constructed</em> liability. Decomposing the {EDUCATION_DECOMPOSITION.dropPts}-point
        funded-ratio drop precisely: redistributing the demo&rsquo;s {fmtM(EDUCATION_NAIVE.target)}{' '}
        across the real ladder&rsquo;s timing raises its present value only to{' '}
        {fmtM(EDUCATION_DECOMPOSITION.redistributedPv)} (funded ratio{' '}
        {pct1(EDUCATION_DECOMPOSITION.redistributedFr)}); the remaining move to the real, complete
        ladder is the undercount effect. The arithmetic attributes ≈
        {EDUCATION_DECOMPOSITION.undercountPts} of the {EDUCATION_DECOMPOSITION.dropPts} points (≈
        {EDUCATION_DECOMPOSITION.undercountSharePct}%) to the too-low, truncated target and only ≈
        {EDUCATION_DECOMPOSITION.misdatingPts} points (≈
        {EDUCATION_DECOMPOSITION.misdatingSharePct}%) to mis-dating. The lesson generalises:
        whenever a multi-date liability is collapsed to a single horizon, the bias is especially
        severe — and dominated by sheer omission — when material flows fall beyond the chosen bullet
        date.
      </P>

      <SubHeading n="6.2" title="Communicating uncertainty honestly" />
      <P>
        The deepest point is that the rate cannot be guaranteed. We advocate communicating funding
        adequacy not as a point but through four complementary channels: Monte Carlo success
        probability and goal-completion ratio; conservative / expected / optimistic scenarios
        spanning the discount-rate and capital-market-assumption disagreement; sensitivity analysis
        (a one-percentage-point cut in expected return moves the base-case success probability by
        ≈14 points); and contribution guardrails that pre-commit the family to small course
        corrections so that no single forecast has to be right.
      </P>
      <Figure
        n={5}
        caption={
          <>
            Funded-ratio guardrails over time. A ±20% band around the initial funded position
            triggers a contribution increase below the lower guardrail and a de-risking (or
            contribution cut) above the upper guardrail; inside the band only a cost-of-living
            adjustment applies (Guyton &amp; Klinger, 2006).
          </>
        }
      >
        <GuardrailFigure />
      </Figure>

      <SubHeading n="6.3" title="Hong Kong-specific considerations" />
      <P>
        Three institutional facts shape the case. First, the HKD peg to USD means USD assets match
        both HKD and USD liabilities, while a peg break is a tail stress, not a base case. Second,
        Hong Kong has no 529-style tax-advantaged vehicle and no capital-gains tax, so the execution
        priority is fee minimisation, and a US 529 is relevant only for a US-person child. Third,
        HKIS-specific fee dynamics — including the refundable debenture and the published fee
        schedule — are modeled directly from the school&rsquo;s actual 2026-27 figures.
      </P>

      <SubHeading n="6.4" title="Limitations and assumptions" />
      <P>
        This methodology is a framework, and its outputs are only as good as its inputs. The
        scenario structure, the inflation escalators, the debenture terms, and the household&rsquo;s
        affordable saving are illustrative. Three modeling caveats apply: the discount rate is a
        choice, not a datum (we report a range); the rate of return cannot be guaranteed (every
        point estimate is the centre of a distribution); and the Monte Carlo engine is deliberately
        simple. Its simplifications — i.i.d.-by-stage Gaussian returns rather than fat-tailed or
        block-bootstrapped joint returns, a single per-path cost shock, and a collapsed currency
        structure — bias the success probabilities upward, so the true figures are if anything
        somewhat below those reported, which strengthens rather than weakens the paper&rsquo;s core
        conclusion.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="7" title="Conclusion" id="conclusion" />
      <P>
        A household education goal is a dated, escalating, multi-currency liability, and it should
        be modeled as one. The prevailing single-bullet DCF fails on its own terms: it truncates the
        horizon, mis-dates the liability, mixes present- and future-value units, mistreats a
        refundable deposit as a cost, and offers no model of affordability, liquidity, or
        uncertainty. Valued against the family&rsquo;s real cash flows over the full 2026–2045
        horizon, these defects manufacture a comforting &ldquo;94% funded&rdquo; headline that a
        correct liability-ladder valuation reduces to ≈84% (base) or ≈72% (elite), to 64–74% once
        the debenture&rsquo;s opportunity cost is counted, and to 54–71% under conservative
        discounting — while raising the required contribution from ≈
        {fmtK(EDUCATION_NAIVE.requiredAnnual)} to roughly{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredLevel)}–
        {fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)} per year and exposing a{' '}
        {fmtM(EDUCATION_HONEST.peakOutflowBase)}–{fmtM(EDUCATION_HONEST.peakOutflowElite)}{' '}
        single-year liquidity peak in {EDUCATION_HONEST.peakYear} the bullet model cannot represent.
        The corrective methodology is an honest, internally consistent assembly of well-established
        components; the central message is methodological humility: because no return can be
        guaranteed, funding adequacy is a distribution to be managed, not a number to be reported.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="" title="References" id="references" />
      <P>
        All academic references were verified against primary sources (publisher pages, DOIs, or
        original PDFs) at the integrity-verification stage; data and institutional sources are
        listed separately. Citation style: APA 7th.
      </P>
      <h3 className="mt-8 font-serif text-[15px] font-semibold uppercase tracking-[0.06em] text-zinc-500">
        Academic references
      </h3>
      <ol className="mt-4 space-y-3">
        {EDUCATION_REFERENCES.map((reference) => (
          <ReferenceItem
            key={`${reference.authors}-${reference.year}-${reference.title}`}
            reference={reference}
          />
        ))}
      </ol>
      <h3 className="mt-10 font-serif text-[15px] font-semibold uppercase tracking-[0.06em] text-zinc-500">
        Data and institutional sources
      </h3>
      <ol className="mt-4 space-y-3">
        {EDUCATION_DATA_SOURCES.map((reference) => (
          <ReferenceItem key={`${reference.authors}-${reference.title}`} reference={reference} />
        ))}
      </ol>
      <p className="mt-10 border-t border-zinc-200 pt-5 font-serif text-[12.5px] leading-[1.6] text-zinc-400">
        Deterministic figures computed by{' '}
        <code className="font-mono">worked_example_cashflows.py</code>; stochastic figures by{' '}
        <code className="font-mono">monte_carlo_engine.py</code> (Python standard library, seeded,
        byte-reproducible). FX: HK$7.8 / US$1. Figures are illustrative of the methodology, not
        advice for any specific family.
      </p>
    </div>
  )
}
