/**
 * Education-funding methodology — rendered as a formal academic working paper.
 * Source of truth: docs/research/2026-06-20-education-funding-methodology/
 * User-supplied paper draft: "Modeling Multi-Horizon Household Education
 * Obligations: A Multi-Period Liability-Driven Investment and Stochastic
 * Planning Framework."
 *
 * The prose, structure, in-text citations (APA 7th), numbered equations, figures,
 * and tables follow the paper directly; every monetary figure is audited output
 * of the companion scripts, surfaced through `educationCapitalModel.ts` so the
 * article cannot drift from the engine. Editorial serif body for the article reading experience;
 * zinc grayscale; KaTeX restyled to inherit currentColor.
 */

import { cn } from '@/lib/utils'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import type { ReactNode } from 'react'
import {
  type AcademicReference,
  EDUCATION_BASE_LIABILITY,
  EDUCATION_DEBENTURE,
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
    <div className="my-8 flex items-center gap-4">
      <div
        className="min-w-0 flex-1 overflow-x-auto text-[15px] leading-none text-strong [&_.katex-display]:my-0 [&_.katex]:text-inherit"
        // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
        dangerouslySetInnerHTML={{ __html: html }}
      />
      <span className="shrink-0 font-sans text-[12px] tabular-nums text-subtle">{label}</span>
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
      className="mt-24 flex scroll-mt-28 items-center justify-center gap-4 text-center font-sans text-[13px] leading-none md:mt-28"
    >
      <span className="h-px w-10 bg-surface-strong" aria-hidden />
      <span className="font-semibold text-foreground">{n.padStart(2, '0')}</span>
      <span className="font-serif text-[18px] font-normal italic leading-tight text-strong md:text-[20px]">
        {title}
      </span>
    </h2>
  )
}

function SubHeading({ n, title }: { n: string; title: string }) {
  return (
    <h3 className="mt-12 font-serif text-[15px] font-semibold leading-snug text-foreground">
      <span className="mr-3 text-muted-foreground">{n}</span> {title}
    </h3>
  )
}

function P({ children }: { children: ReactNode }) {
  return <p className="mt-5 font-serif text-[18px] leading-[1.82] text-strong">{children}</p>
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
    <figure className="my-14">
      <div className="border-y border-border bg-background py-6">{children}</div>
      <figcaption className="mt-4 font-serif text-[14px] leading-[1.55] text-muted-foreground">
        <span className="font-semibold text-strong">Figure {n}.</span> {caption}
      </figcaption>
    </figure>
  )
}

function TableCaption({ n, caption }: { n: number; caption: ReactNode }) {
  return (
    <div className="mb-3 mt-10 font-serif text-[14px] leading-[1.55] text-muted-foreground">
      <span className="font-semibold text-strong">Table {n}.</span> {caption}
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
                className="fill-disabled"
              />
            )}
            {usdVal > 0 && (
              <rect
                x={x}
                y={padT + plotH - hkdHeight - usdHeight}
                width={barW}
                height={usdHeight}
                rx={1}
                className={isPeak ? 'fill-foreground' : 'fill-muted-foreground'}
              />
            )}
            {labelYears.has(year) ? (
              <text
                x={x + barW / 2}
                y={H - 8}
                textAnchor="middle"
                className={cn('fill-subtle text-[9px]', isPeak && 'fill-strong')}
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
        <path d={areaPath(equityTop, zeros)} className="fill-strong" />
        <path d={areaPath(bondTop, equityTop)} className="fill-subtle" />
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
            className="fill-subtle text-[9px]"
          >
            {s.yearsToGoal}
          </text>
        ))}
      </svg>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-serif text-[12px] text-muted-foreground">
        <Swatch className="bg-zinc-700" label="Equity" />
        <Swatch className="bg-zinc-400" label="Bond (IG / Treasury)" />
        <Swatch className="bg-surface-pressed" label="Cash & short-duration" />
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
    { label: 'Required, level annuity-due', value: requiredLevel, className: 'bg-inverse' },
    { label: 'Required, growing at 3%', value: requiredGrowing, className: 'bg-zinc-500' },
    {
      label: 'Required, incl. debenture drag',
      value: requiredInclDebenture,
      className: 'bg-zinc-400',
    },
    { label: 'Illustrative affordable', value: affordable, className: 'bg-surface-strong' },
  ]
  const max = Math.max(...bars.map((b) => b.value))

  return (
    <div className="space-y-3.5">
      {bars.map((bar) => (
        <div key={bar.label}>
          <div className="flex items-baseline justify-between font-serif text-[13px]">
            <span className="text-secondary-text">{bar.label}</span>
            <span className="font-semibold tabular-nums text-foreground">{fmtK(bar.value)}/yr</span>
          </div>
          <div className="mt-1 h-2 overflow-hidden rounded-full bg-muted">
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
      <path d={line('p90')} className="stroke-subtle" fill="none" strokeWidth={1.2} />
      <path d={line('p10')} className="stroke-subtle" fill="none" strokeWidth={1.2} />
      <path d={line('p50')} className="stroke-foreground" fill="none" strokeWidth={2} />
      {points.map((p, i) =>
        labelYears.has(p.year) ? (
          <text
            key={p.year}
            x={xAt(i)}
            y={H - 8}
            textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}
            className="fill-subtle text-[9px]"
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
        className="stroke-disabled"
        strokeWidth={1}
        strokeDasharray="3 3"
      />
      <line
        x1={0}
        y1={yAt(lo)}
        x2={W}
        y2={yAt(lo)}
        className="stroke-disabled"
        strokeWidth={1}
        strokeDasharray="3 3"
      />
      <path d={frLine} className="stroke-foreground" fill="none" strokeWidth={2} />
      <text x={6} y={yAt(hi) - 5} className="fill-subtle text-[9px]">
        de-risk above upper guardrail
      </text>
      <text x={6} y={yAt(lo) + 12} className="fill-subtle text-[9px]">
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
          <tr className="border-b border-border-strong text-left text-muted-foreground">
            <th className="py-2 pr-3 font-semibold">Years to goal</th>
            <th className="py-2 pr-3 text-right font-semibold">Equity</th>
            <th className="py-2 pr-3 text-right font-semibold">Bond</th>
            <th className="py-2 pr-3 text-right font-semibold">Cash</th>
            <th className="py-2 pr-3 font-semibold">Stage μ</th>
            <th className="py-2 text-right font-semibold">Engine μ / σ</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-soft">
          {EDUCATION_GLIDE_PATH.map((stage) => (
            <tr key={stage.yearsToGoal}>
              <td className="py-2 pr-3 font-medium tabular-nums text-strong">
                {stage.yearsToGoal}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-secondary-text">{stage.equity}%</td>
              <td className="py-2 pr-3 text-right tabular-nums text-secondary-text">{stage.bond}%</td>
              <td className="py-2 pr-3 text-right tabular-nums text-secondary-text">{stage.cash}%</td>
              <td className="py-2 pr-3 tabular-nums text-secondary-text">{stage.mu}</td>
              <td className="py-2 text-right tabular-nums text-strong">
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
          <tr className="border-b border-border-strong text-left text-muted-foreground">
            <th className="py-2 pr-3 font-semibold">Year</th>
            <th className="py-2 pr-3 text-right font-semibold">Nominal outflow</th>
            <th className="py-2 font-semibold">Note</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-soft">
          {years.map((year) => {
            const isPeak = year === EDUCATION_HONEST.peakYear
            return (
              <tr key={year} className={isPeak ? 'bg-surface-soft font-semibold text-foreground' : ''}>
                <td className="py-1.5 pr-3 tabular-nums text-strong">{year}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums text-strong">
                  {EDUCATION_BASE_LIABILITY[year].toLocaleString('en-US')}
                </td>
                <td className="py-1.5 text-[12px] text-muted-foreground">{LADDER_NOTES[year] ?? ''}</td>
              </tr>
            )
          })}
          <tr className="border-t border-border-strong font-semibold text-foreground">
            <td className="py-2 pr-3">Total</td>
            <td className="py-2 pr-3 text-right tabular-nums">
              {EDUCATION_HONEST.realNominalLiability.toLocaleString('en-US')}
            </td>
            <td className="py-2 text-[12px] font-normal text-muted-foreground">nominal, excl. debenture</td>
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
          <tr className="border-b border-border-strong text-left text-muted-foreground">
            <th className="py-2 pr-3 font-semibold">Scenario</th>
            <th className="py-2 pr-3 text-right font-semibold">Nominal total</th>
            <th className="py-2 pr-3 text-right font-semibold">PV @ 4.5% → FR</th>
            <th className="py-2 pr-3 text-right font-semibold">PV @ 3.0% → FR</th>
            <th className="py-2 text-right font-semibold">PV @ 2.0% → FR</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-soft">
          {EDUCATION_DISCOUNT_SENSITIVITY.map((row) => (
            <tr key={row.scenario}>
              <td className="py-2 pr-3 font-medium text-strong">{row.scenario}</td>
              <td className="py-2 pr-3 text-right tabular-nums text-secondary-text">
                {fmtM(row.nominal)}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-strong">
                {fmtM(row.pv45)} → <span className="font-semibold">{pct1(row.fr45)}</span>
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-secondary-text">
                {fmtM(row.pv30)} → {pct1(row.fr30)}
              </td>
              <td className="py-2 text-right tabular-nums text-secondary-text">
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
          <tr className="border-b border-border-strong text-left text-muted-foreground">
            <th className="py-2 pr-3 font-semibold">Contribution (2026–2038)</th>
            <th className="py-2 pr-3 text-right font-semibold">
              <KatexInline tex="P_{\text{succ}}" />
            </th>
            <th className="py-2 pr-3 text-right font-semibold">Mean GC</th>
            <th className="py-2 text-right font-semibold">GC 10th pctile</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-soft">
          {EDUCATION_STOCHASTIC.map((row) => (
            <tr key={row.contribution}>
              <td className="py-2 pr-3 tabular-nums text-strong">
                {fmtK(row.contribution)}/yr{' '}
                <span className="text-[12px] text-subtle">— {row.note}</span>
              </td>
              <td className="py-2 pr-3 text-right font-semibold tabular-nums text-foreground">
                {pct1(row.pSucc)}
              </td>
              <td className="py-2 pr-3 text-right tabular-nums text-secondary-text">
                {pct1(row.gcMean)}
              </td>
              <td className="py-2 text-right tabular-nums text-secondary-text">{pct1(row.gcP10)}</td>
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
          <tr className="border-b border-border-strong text-left text-muted-foreground">
            <th className="py-2 pr-3 font-semibold">Dimension</th>
            <th className="py-2 pr-3 font-semibold">Conventional single-horizon DCF</th>
            <th className="py-2 font-semibold">Proposed methodology (base case)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-soft align-top">
          {rows.map(([dim, naive, proposed]) => (
            <tr key={dim}>
              <td className="py-2 pr-3 font-medium text-strong">{dim}</td>
              <td className="py-2 pr-3 text-muted-foreground">{naive}</td>
              <td className="py-2 text-strong">{proposed}</td>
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
    <li className="pl-7 -indent-7 font-serif text-[14px] leading-[1.6] text-strong">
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
          <tr className="border-b border-border-strong text-left text-muted-foreground">
            <th className="py-2 pr-3 font-semibold">Sleeve</th>
            <th className="py-2 pr-3 font-semibold">Currency · window</th>
            <th className="py-2 font-semibold">Posture</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-soft align-top">
          {EDUCATION_SLEEVES.map((sleeve) => (
            <tr key={sleeve.id}>
              <td className="py-2 pr-3 font-medium text-strong">
                {sleeve.id} — {sleeve.name}
              </td>
              <td className="py-2 pr-3 tabular-nums text-secondary-text">
                {sleeve.currency} · {sleeve.window}
              </td>
              <td className="py-2 text-secondary-text">
                {sleeve.posture}
                <span className="mt-0.5 block text-[12px] text-subtle">{sleeve.note}</span>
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

export type EducationMethodologyLanguage = 'en' | 'cn'

function EducationMethodologyEn() {
  return (
    <div className="font-serif">
      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="1" title="Introduction" id="introduction" />
      <P>
        Funding primary, secondary, and higher education represents one of the largest and most
        rigid financial obligations a household undertakes. In contrast to retirement planning,
        where the decumulation phase is elastic and consumption can be adjusted dynamically,
        academic enrollment dates are strictly fixed. Tuition payments must be satisfied according
        to a predetermined temporal schedule and denominated in specific currencies, regardless of
        contemporary capital market conditions.
      </P>
      <P>
        For multinational households, this asset-liability management challenge is compounded by
        multi-currency cash flow mismatches, extended multi-decade planning horizons, and
        education-specific inflation rates that historically exceed headline consumer price indexes
        and the expected returns of conservative investment portfolios. Despite these structural
        characteristics, both academic literature and commercial financial planning tools frequently
        resort to simplified single-horizon discounted cash flow models. These conventional models
        typically estimate an aggregate future cost at a single terminal date, discount this lump
        sum at a constant expected portfolio return, and report a static funded ratio against
        current assets. This paper identifies five structural defects inherent in such conventional
        models:
      </P>
      <ol className="mt-4 space-y-3 font-serif text-[16px] leading-[1.72] text-strong">
        <li className="pl-6 -indent-6">
          <strong>1. Horizon truncation and cash flow mis-dating.</strong> Collapsing primary,
          secondary, and university cash flows into a single terminal date truncates the liability
          horizon, resulting in the omission of material cash flows that occur after the assumed
          terminal date.
        </li>
        <li className="pl-6 -indent-6">
          <strong>2. Homogeneous return and volatility assumptions.</strong> Applying a static
          expected return and volatility parameter across the entire planning horizon ignores the
          divergent risk-tolerance profiles appropriate for near-term school withdrawals versus
          long-term university assets.
        </li>
        <li className="pl-6 -indent-6">
          <strong>3. Unit inconsistencies.</strong> The concurrent display of nominal future-value
          assets alongside present-value funded ratios violates basic financial accounting
          principles by mixing nominal future dollars with real present-value dollars.
        </li>
        <li className="pl-6 -indent-6">
          <strong>4. Incorrect treatment of refundable assets.</strong> Charging the full nominal
          cost of refundable school debentures as a consumed cost fails to recognize their economic
          nature as par-refundable deposits, whose true economic drag is restricted to the
          opportunity cost of locked capital.
        </li>
        <li className="pl-6 -indent-6">
          <strong>5. Absence of solvency feasibility analyses.</strong> Relying solely on actuarial
          discounting fails to incorporate the household&rsquo;s dynamic income, saving capacity, or
          intertemporal budget constraints.
        </li>
      </ol>
      <P>
        To address these limitations, this paper integrates established frameworks from goals-based
        wealth management, corporate liability-driven investing, household lifecycle finance, and
        stochastic dynamic programming. We present an internally consistent methodology for modeling
        household educational goals, establishing its theoretical foundations, mathematical
        formulations, and empirical boundary conditions.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="2" title="Theoretical Foundations" id="related-work" />

      <SubHeading n="2.1" title="Lifecycle and goals-based wealth management" />
      <P>
        The modern theory of household intertemporal portfolio choice originates from the lifecycle
        investment models of Merton (1969, 1971), which established that asset allocation must
        reflect the multi-period structure of future consumption liabilities rather than static risk
        preferences. While classical mean-variance optimization (Markowitz, 1952) provides a
        single-period efficient frontier, it lacks the multi-period capacity to address dated,
        sequential liabilities. Behavioral portfolio theory (Shefrin &amp; Statman, 2000) addresses
        this by modeling investors as holding distinct mental accounts, with Chhabra (2005)
        operationalizing this into a floor-and-ceiling wealth allocation framework.
      </P>
      <P>
        Das, Markowitz, Scheid, and Statman (2010) reconciled behavioral mental accounting with
        mean-variance efficiency, proving that an aggregate portfolio assembled from individual
        goal-specific sub-portfolios can lie on the global efficient frontier. This validates the
        multi-sleeve asset allocation architecture developed in this study.
      </P>

      <SubHeading n="2.2" title="Liability-driven investing, ALM, and immunization" />
      <P>
        When household goals are formalized as multi-period liabilities, the analytical framework
        converges with the liability-driven investment and immunization models used by pension
        funds. Redington (1952) established the principles of asset-liability duration matching to
        immunize portfolios against interest rate shocks. Sharpe and Tint (1990) generalized this
        mean-variance optimization to a surplus framework, formally introducing the liability vector
        into the objective function. Leibowitz, Kogelman, and Bader (1992) extended surplus
        optimization with explicit shortfall constraints.
      </P>
      <P>
        For near-term, near-certain liabilities, cash-flow matching with held-to-maturity
        instruments represents the robust frontier, whereas longer-term obligations are immunized
        via rolling bond ladders that transition into cash-flow matching as the horizon shortens
        (Fong &amp; Vasicek, 1984).
      </P>

      <SubHeading n="2.3" title="Discount-rate selection" />
      <P>
        The selection of the appropriate discount rate remains a core debate in actuarial science.
        While the opportunity-cost perspective discounts liabilities at the expected return of the
        investment portfolio (Pfau &amp; Kitces, 2014), the liability-matching perspective dictates
        discounting at the yield of risk-free instruments that would match and defease the liability
        stream (Mindlin, 2009). This study addresses this debate by modeling the discount rate as an
        explicit decision parameter and reporting funded ratios across a realistic range of rates.
      </P>

      <SubHeading n="2.4" title="Shortfall, safety-first, and Monte Carlo" />
      <P>
        Because portfolio returns are stochastic, the funded ratio is a random variable. Shortfall
        and safety-first optimization, formalized by Roy (1952) and Telser (1955), seek to minimize
        the probability that wealth falls below a critical survival threshold. Modern wealth
        planning operationalizes these risk metrics via Monte Carlo simulations (Bengen, 1994), with
        Frank and Blanchett (2010) advocating magnitude-aware measures such as the goal-completion
        ratio to provide a richer multi-dimensional assessment of solvency risk.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="3" title="Mathematical Model and Problem Formulation" id="problem" />
      <P>
        We model the household planning horizon over a discrete annual grid{' '}
        <KatexInline tex="t = 0, 1, \dots, T" />, where <KatexInline tex="t=0" /> represents the
        current period (2026) and <KatexInline tex="T" /> represents the final year of educational
        outlays (2045, such that <KatexInline tex="T=19" />
        ). Let <KatexInline tex="K" /> denote the set of educational obligation components, where
        each component <KatexInline tex="k \in K" /> is active over a specific subset of dates{' '}
        <KatexInline tex="T_k" />. Let <KatexInline tex="\ell_{k,0}" /> represent the real,
        base-year annual cost of component <KatexInline tex="k" />, and let{' '}
        <KatexInline tex="g_k" /> represent the component-specific inflation escalator.
      </P>
      <P>
        The household holds earmarked assets <KatexInline tex="A_0" /> at <KatexInline tex="t=0" />{' '}
        and commits to an annual contribution <KatexInline tex="C_t" /> paid as an annuity-due. The
        asset allocation is governed by a time-varying weight vector <KatexInline tex="w(t)" /> over
        risky and risk-free assets, characterized by joint moments{' '}
        <KatexInline tex="(\mu, \Sigma)" />. The decision problem is to value the dated liability
        stream consistently, compare it with earmarked assets, identify the contribution required to
        close the gap, and test whether that plan survives stochastic return and cost paths.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading
        n="4"
        title="Multi-Sleeve Allocation and Asset-Liability Matching"
        id="methodology"
      />

      <SubHeading n="4.1" title="The liability cash-flow ladder, present value, and funded ratio" />
      <P>
        The nominal educational liability in year <KatexInline tex="t" /> is constructed as a
        component-by-component liability ladder rather than a single future bullet. Each
        year&rsquo;s outflow is escalated by its component-specific inflation rate and discounted at
        the relevant horizon:
      </P>
      <Equation
        tex="L_t = \sum_{k \in K} \ell_{k,0}\,(1+g_k)^{t}\,\mathbf{1}\!\left[t \in T_k\right]"
        label="(1)"
      />
      <Equation tex="PV_0(L) = \sum_{t=0}^{T} \frac{L_t}{(1+r_d)^{t}}" label="(2)" />
      <P>
        where <KatexInline tex="r_d" /> may be represented as a single discount rate or as a term
        structure of discount rates at each horizon. Following the Sharpe-Tint (1990) surplus
        optimization framework, the household&rsquo;s surplus and funded ratio are defined against
        the remaining liability stream, and the liability-aware allocation objective maximizes the
        expected utility of portfolio surplus:
      </P>
      <Equation tex="FR_0 = \frac{A_0}{PV_0(L)}, \qquad S_0 = A_0 - PV_0(L)" label="(3)" />
      <Equation
        tex="\max_{w}\; \mathbb{E}[Z] - \frac{\lambda}{2}\,\mathrm{Var}(Z), \qquad Z = R_A - k\,\frac{L_0}{A_0}\,R_L"
        label="(4)"
      />
      <P>
        Refundable debentures are modeled as a cash outflow of principal followed by a nominal
        refund at redemption. The economic cost at <KatexInline tex="t=0" /> is the present value of
        the opportunity cost of locked capital, not the full face value of the deposit:
      </P>
      <Equation
        tex="\text{Cost}^{\text{deb}}_0 = D - \frac{D}{(1+r_d)^{\,t_{\text{redeem}}}}"
        label="(5)"
      />

      <SubHeading n="4.2" title="Asset allocation: two-sleeve, years-to-goal glide path" />
      <P>
        We replace the homogeneous asset pool assumption with a multi-sleeve, years-to-goal glide
        path framework. Earmarked assets are segmented into two distinct, currency-matched sleeves,
        representing the independent optimization of sub-portfolios described by Das et al. (2010).
        Sleeve A is dedicated to secondary education outlays, which are denominated in local
        currency and are near or currently in the withdrawal phase. Sleeve B is dedicated to higher
        education outlays, which are denominated in foreign currency with a longer duration.
      </P>
      <TableCaption
        n={1}
        caption="Years-to-goal glide schedule used to condition the multi-sleeve stochastic engine."
      />
      <GlideScheduleTable />
      <Figure
        n={2}
        caption={
          <>
            Two-sleeve glide path. Longer-term university assets begin with higher risky-asset
            exposure and de-risk as enrollment approaches, while near-term school outlays are
            positioned for liability matching.
          </>
        }
      >
        <GlidePathFigure />
      </Figure>
      <TableCaption n={2} caption="Two ring-fenced, currency-matched sleeves (Das et al., 2010)." />
      <SleeveTable />
      <P>
        The dynamic asset allocation glide path is calibrated across six developmental stages based
        on years remaining until the goal. Near-term outlays are cash-flow matched with
        held-to-maturity sovereign bills and high-grade corporate bonds to eliminate reinvestment
        and mark-to-market risks. Longer-term outlays are duration-matched using a rolling bond
        ladder that transitions into cash-flow matching as each tranche crosses the five-year
        horizon. Inflation-linked bonds and equities serve as hedges against unexpected educational
        service inflation.
      </P>

      <SubHeading n="4.3" title="Savings feasibility: required versus affordable" />
      <P>
        Discounting identifies the required capital gap, but it does not determine whether the
        household can actually sustain the necessary savings path. Let the funding gap be{' '}
        <KatexInline tex="G = PV_0(L) - A_0" />. The level contribution required to close it, as an
        annuity-due over <KatexInline tex="N" /> years, and the feasibility index are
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
        where <KatexInline tex="\varphi \geq 1" /> indicates feasibility. This converts the
        actuarial valuation into an intertemporal budget constraint, making the difference between a
        mathematically required contribution and an actually affordable contribution explicit.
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
        Because deterministically calculated contributions are evaluated at expected returns, they
        can mask substantial path dependency. We therefore simulate the funded ratio distribution
        using glide-path-conditioned Monte Carlo paths. For each path <KatexInline tex="j" /> and
        year <KatexInline tex="t" />, wealth evolves as a no-borrow process in which the asset
        weights <KatexInline tex="w(t)" /> follow the glide path:
      </P>
      <Equation
        tex="W^{(j)}_{t+1} = \bigl(W^{(j)}_t + C_t - L^{(j)}_t\bigr)\bigl(1 + w(t)^{\top} r^{(j)}_{t+1}\bigr)"
        label="(8)"
      />
      <P>
        We report the probability that every educational obligation is met in full, alongside a
        magnitude-aware goal-completion ratio:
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
        The success probability is the fraction of paths in which no payment is ever missed. The
        goal-completion ratio reports the average fraction of total liabilities funded across paths,
        allowing shortfall severity to be distinguished from a binary pass/fail outcome.
      </P>

      <SubHeading n="4.5" title="Dynamic adjustment: funded-ratio guardrails" />
      <P>
        Funding is not a one-time calculation. Each year the funded ratio is recomputed on the
        remaining liability stream and compared with dynamic guardrails:
      </P>
      <Equation
        tex="FR_t = \frac{W_t}{PV_t\!\left(L_{\geq t}\right)}, \qquad [FR_{\text{low}},\; FR_{\text{high}}]"
        label="(11)"
      />
      <P>
        If <KatexInline tex="FR_t" /> falls below the lower guardrail, the household raises
        contributions. If the funded ratio rises above the upper guardrail, the portfolio may
        de-risk or future contributions may be moderated. The guardrail converts static savings
        planning into an adaptive control mechanism for household solvency risk.
      </P>

      <SubHeading n="4.6" title="Beyond the savings rate" />
      <P>
        A complete plan must also recognize that the primary accumulator&rsquo;s future saving
        capacity is itself a bond-like human-capital asset. The education goal therefore requires
        both investment governance and protection planning: liquidity for non-deferrable payments,
        contribution guardrails for adverse markets, and insurance sized against the present value
        of remaining educational obligations.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading
        n="5"
        title="Empirical Application: The Hong Kong Multinational Household"
        id="worked-example"
      />
      <P>
        We apply this multi-period framework to a representative Hong Kong household funding two
        children through international primary and secondary education and elite US higher
        education. The empirical application spans the 2026 to 2045 planning horizon. Every monetary
        figure is computed deterministically by the companion script{' '}
        <code className="rounded bg-muted px-1 py-0.5 font-mono text-[12px] text-strong">
          worked_example_cashflows.py
        </code>{' '}
        and the stochastic figures by{' '}
        <code className="rounded bg-muted px-1 py-0.5 font-mono text-[12px] text-strong">
          monte_carlo_engine.py
        </code>{' '}
        (Python standard library only); both reproduce exactly under independent recomputation.
        Child A enters primary school in 2026 and graduates secondary school in 2038, followed by
        university enrollment from 2039 to 2042. Child B is three years younger, with university
        enrollment running from 2042 to 2045.
      </P>

      <SubHeading n="5.1" title="Parameter calibration and cost anchors" />
      <P>
        Primary and secondary tuition outlays are anchored to the official 2026 to 2027 fee schedule
        of the Hong Kong International School (HKIS), with tuition inflation modeled at 4% annually.
        Higher education outlays are anchored to the College Board (2025) cost of attendance
        database, representing an initial annual cost of US$65,470, equivalent to HK$510,666 under
        the 7.75 to 7.85 currency board system, with university cost inflation modeled at 5%
        annually. The refundable school debenture is calibrated at HK$3.00M, requiring a fifteen
        year hold with no nominal interest.
      </P>

      <SubHeading n="5.2" title="The conventional single-horizon baseline (the 94% artifact)" />
      <P>
        The conventional model collapses the multi-horizon liability stream into a single lump sum
        of {fmtM(EDUCATION_NAIVE.target)} due in 2038, discounting this target at a constant
        expected return of 4.5%:
      </P>
      <Equation
        tex="PV^{\text{naive}}_0 = \frac{17.4}{(1.045)^{12}} \approx \text{HK\$10.26M}, \qquad FR^{\text{naive}}_0 = \frac{9.6}{10.26} \approx 93.6\%"
        label="(12)"
      />
      <P>
        The corresponding sinking-fund calculation estimates a level required contribution of
        approximately {fmtK(EDUCATION_NAIVE.requiredAnnual)} annually. This high funded ratio
        suggests that the household&rsquo;s goal is virtually secured, advising immediate asset
        de-risking.
      </P>

      <SubHeading n="5.3" title="The multi-period liability ladder" />
      <P>
        Re-valuing the obligations as a dated, escalating liability ladder reveals a total nominal
        outlay of {fmtM(EDUCATION_HONEST.realNominalLiability)} excluding the refundable debenture.
        At a 4.5% discount rate, the true present value of these liabilities is{' '}
        {fmtM(EDUCATION_HONEST.realPresentValue)}, reducing the funded ratio to{' '}
        {pct1(EDUCATION_HONEST.honestFundedRatio)}. This honest valuation reveals two structural
        realities that are invisible to the conventional model: the largest cash outlays occur after
        2038, and the 2042 dual-enrollment year produces a concentrated liquidity stress.
      </P>
      <Figure
        n={1}
        caption={
          <>
            Annual nominal education outflow, 2026–2045 (base case, HKD; refundable debenture
            excluded). HKD K-12 (light), USD university (mid), and the {EDUCATION_HONEST.peakYear}{' '}
            peak (dark) when both children overlap in university.
          </>
        }
      >
        <LiabilityLadderFigure />
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-serif text-[12px] text-muted-foreground">
          <Swatch className="bg-surface-strong" label="HKD (K-12)" />
          <Swatch className="bg-zinc-500" label="USD (university)" />
          <Swatch className="bg-inverse" label={`Peak ${EDUCATION_HONEST.peakYear}`} />
        </div>
      </Figure>
      <TableCaption
        n={3}
        caption="The honest per-year nominal cash-flow ladder (base case, HKD), excluding the refundable debenture."
      />
      <CashflowLadderTable />

      <SubHeading n="5.4" title="Sensitivity analysis and cost scenarios" />
      <P>
        The funded ratio is highly sensitive to the choice of discount rate and the assumed higher
        education path. A lower, more liability-matched discount rate raises the present value of a
        near-certain, inflation-linked tuition stream and lowers the funded ratio. Table 3 presents
        the household&rsquo;s funded ratio across a range of discount rates and cost paths.
      </P>
      <TableCaption
        n={3}
        caption="Funded ratio sensitivity matrix across base and elite path scenarios."
      />
      <DiscountSensitivityTable />

      <SubHeading n="5.5" title="Debenture opportunity cost correction" />
      <P>
        Treating the nominal {fmtM(EDUCATION_DEBENTURE.face)} debenture as an immediate consumption
        expense represents a double-counting error. Properly modeled as a par-refundable deposit
        with a fifteen year hold, the true economic cost at <KatexInline tex="t=0" /> is restricted
        to its capital lock-up opportunity cost. At a 4.5% discount rate, this opportunity cost is{' '}
        {fmtM(EDUCATION_DEBENTURE.opportunityCost)}. Incorporating this opportunity cost adjusts the
        effective liability present value to {fmtM(EDUCATION_DEBENTURE.effectivePvBase)}, resulting
        in an adjusted funded ratio of {pct1(EDUCATION_DEBENTURE.fundedRatioBase)} for the base
        scenario and {pct1(EDUCATION_DEBENTURE.fundedRatioElite)} for the elite scenario.
      </P>

      <SubHeading n="5.6" title="Required versus affordable contributions" />
      <P>
        Under the multi-period base-case ladder, the true funding gap of{' '}
        {fmtM(EDUCATION_FEASIBILITY.gap)} requires an annual level contribution of{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredLevel)}, more than double the conventional model&rsquo;s
        estimate of {fmtK(EDUCATION_NAIVE.requiredAnnual)}. Incorporating the debenture&rsquo;s
        opportunity cost increases the required annual contribution to{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)}. If affordable saving capacity is
        constrained to {fmtK(EDUCATION_FEASIBILITY.affordable)} annually, the feasibility index
        falls below unity once the debenture is funded honestly, indicating structural infeasibility
        in contrast to the false comfort reported by the conventional model.
      </P>

      <SubHeading n="5.7" title="Stochastic simulation and insolvency risk" />
      <P>
        To assess sequence-of-returns and inflation risk, we run a glide-path-conditioned Monte
        Carlo simulation using {EDUCATION_HONEST.monteCarloPaths.toLocaleString('en-US')} seeded
        paths. The simulation tracks a dynamic no-borrow wealth accumulation process in which asset
        returns are drawn from the time-varying glide path schedule and liability costs are subject
        to stochastic cost shocks. A path is classified as successful only if the household
        maintains positive wealth and satisfies all educational outlays in full across the entire
        2026 to 2045 horizon.
      </P>

      <SubHeading n="5.8" title="Monte Carlo outcomes" />
      <P>
        The stochastic outcomes reveal that the deterministically calculated &ldquo;fully
        funded&rdquo; contribution of {fmtK(EDUCATION_HONEST.requiredLevelContribution)} fails to
        satisfy obligations in a large share of simulated futures. This shortfall risk occurs
        because deterministic present values are evaluated at expected return, whereas actual return
        paths are sensitive to early drawdowns and to the timing of the university cash-flow peak.
        The percentile fan of the wealth path is shown in Figure 4.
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
        At {fmtK(EDUCATION_HONEST.requiredLevelContribution)} per year, the plan succeeds in only{' '}
        {pct1(EDUCATION_HONEST.successAtRequired)} of simulated paths. Raising annual savings to the
        illustrative affordable capacity improves the distribution but still leaves material
        insolvency risk. Reaching 80% and 90% success probability requires annual contributions of
        approximately {fmtK(EDUCATION_HONEST.contributionFor80)} and{' '}
        {fmtK(EDUCATION_HONEST.contributionFor90)}, respectively.
      </P>

      <SubHeading n="5.9" title="Summary of the contrast" />
      <P>
        The two methods do not disagree at the margin; they disagree about whether the household has
        a solvency problem. The conventional model says the goal is essentially secured; the
        multi-period liability model shows that the obligation requires materially higher
        contributions, explicit treatment of the refundable debenture, and stochastic governance
        around the 2042 dual-enrollment liquidity peak.
      </P>
      <TableCaption
        n={6}
        caption="Conventional single-horizon DCF versus the proposed liability-driven methodology."
      />
      <ContrastTable />

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="6" title="Discussion and Policy Implications" id="discussion" />

      <SubHeading n="6.1" title="What the contrast really shows" />
      <P>
        The divergence between a 94% funded ratio and a materially lower adjusted multi-period ratio
        is not primarily a matter of capital market assumptions, but a direct consequence of
        liability construction. Mathematically, collapsing a multi-period liability stream into a
        single terminal date introduces a truncation bias that scales with the duration and skewness
        of the cash flows. The bias is especially severe when significant outlays occur after the
        selected terminal date, as is typical in multi-child households.
      </P>

      <SubHeading n="6.2" title="Dynamic funded-ratio guardrails" />
      <P>
        Household wealth planning must move beyond static savings targets. The first governance
        layer is a feedback controller that triggers pre-committed contribution adjustments when the
        funded ratio breaches predetermined upper or lower thresholds, such as plus or minus 20%.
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

      <SubHeading n="6.3" title="Human capital and institutional execution" />
      <P>
        The second governance layer is human-capital hedging. The primary accumulator&rsquo;s future
        saving capacity is a bond-like asset, so term life insurance should be sized to match the
        net present value of the educational obligations. The third execution layer is institutional
        fee optimization. Since Hong Kong does not offer capital-gains tax advantages or dedicated
        educational savings vehicles, the dominant execution lever remains fee minimization and
        cautious avoidance of high-fee investment-linked insurance products.
      </P>

      <SubHeading n="6.4" title="Communicating uncertainty honestly" />
      <P>
        Funding adequacy should be communicated as a probability distribution rather than a single
        static metric. Monte Carlo success probability, goal-completion ratio, discount-rate
        sensitivity, and contribution guardrails each expose a different dimension of solvency risk.
        Together they reduce the false precision introduced by a single deterministic funded ratio.
      </P>

      {/* ----------------------------------------------------------------- */}
      <SectionHeading n="7" title="Conclusion" id="conclusion" />
      <P>
        This study develops a mathematically consistent, liability-driven investment framework for
        modeling household educational obligations. We demonstrate that conventional single-horizon
        discounted cash flow models systematically understate liability present values, miscalculate
        savings feasibility, and obscure critical cash-flow and currency risks. By restructuring
        educational goals as a dated, multi-currency liability ladder, households can identify
        concentrated liquidity stresses, such as the 2042 dual-enrollment peak, and calibrate
        robust, stochastic asset allocation strategies. Ultimately, because capital market returns
        cannot be guaranteed, household financial solvency is a probability distribution to be
        dynamically managed rather than a single metric to be statically reported.
      </P>

      {/* ----------------------------------------------------------------- */}
      <h2
        id="references"
        className="mt-24 scroll-mt-28 text-center font-serif text-[20px] font-normal italic leading-tight text-strong md:mt-28"
      >
        References
      </h2>
      <ol className="mt-4 space-y-3">
        {EDUCATION_REFERENCES.map((reference) => (
          <ReferenceItem
            key={`${reference.authors}-${reference.year}-${reference.title}`}
            reference={reference}
          />
        ))}
      </ol>
    </div>
  )
}

function EducationMethodologyCn() {
  return (
    <div className="font-serif">
      <SectionHeading n="1" title="引言" id="introduction" />
      <P>
        在家庭面临的所有财务负债中，子女的教育开支是规模最大且最难以推迟的刚性债务之一。与退休规划不同，退休后的去累积阶段具有较高的弹性，个人消费支出可以根据市场环境进行动态调整。然而，学校的入学时间是完全固定的，学费必须按照既定的时间表支付，并且以特定的货币进行结算，这一过程完全不以现代资本市场的波动为转移。
      </P>
      <P>
        对于跨国移居家庭而言，由于存在多币种现金流错配、超长期的规划视界，以及教育领域特有的、长期超越居民消费价格指数（CPI）和保守投资组合预期收益率的通货膨胀率，这一资产负债管理挑战变得更加严峻。尽管这些结构性特征在现实中客观存在，但在现有的学术文献和商业财务规划实务中，人们仍频繁求助于简化版的单期折现现金流模型。本文指出，此类传统模型存在五个核心的结构性缺陷：
      </P>
      <ol className="mt-4 space-y-3 font-serif text-[16px] leading-[1.72] text-strong">
        <li className="pl-6 -indent-6">
          <strong>1. 视界截断与现金流时序错配。</strong>
          将初等、中等和高等教育阶段的现金流压缩至单一终端节点的做法截断了债务视界，导致终端节点之后发生的实质性现金流被完全排除在目标估值之外。
        </li>
        <li className="pl-6 -indent-6">
          <strong>2. 同质化的收益率与波动率假设。</strong>
          在整个规划视界内应用静态的预期收益率和波动率参数，忽视了近期教育提取资金与远期大学基金资产在风险承受能力上的巨大差异。
        </li>
        <li className="pl-6 -indent-6">
          <strong>3. 计量单位不一致。</strong>
          将名义未来价值资产与现值资金覆盖率在同一指标中并列，混淆了未来名义价值与当前实际价值，违背了基础财务会计原则。
        </li>
        <li className="pl-6 -indent-6">
          <strong>4. 学校可退还债券的会计错判。</strong>
          将名义金额巨大的可退还学校债券全额计入消费成本，忽视了其作为等价退还存款的经济本质，从而没有认识到该笔资金的实际经济机会成本仅限于资本被锁定期间的利息损失。
        </li>
        <li className="pl-6 -indent-6">
          <strong>5. 缺乏偿付能力可行性分析。</strong>
          单纯依赖精算折现的方法无法将家庭的动态收入流、储蓄能力或跨期预算约束纳入考量。
        </li>
      </ol>
      <P>
        为了解决上述局限性，本文融合了目标驱动型财富管理、企业资产负债驱动型投资、家庭生命周期金融和随机动态规划等经典框架。我们提出了一种具有高度内部一致性的家庭教育目标建模方法，并阐明了其理论基础、数学公式和实证边界条件。
      </P>

      <SectionHeading n="2" title="理论基础" id="related-work" />
      <SubHeading n="2.1" title="生命周期与目标驱动型财富管理" />
      <P>
        现代家庭跨期组合选择理论源于 Merton 于 1969 年和 1971
        年提出的生命周期投资模型，该理论确立了资产配置必须反映未来多期消费债务的结构，而非静态的风险偏好。虽然
        Markowitz 在 1952
        年提出的经典均值方差优化模型提供了单期有效前沿，但它缺乏解决具有特定时间节点的序列化债务的多期处理能力。Behavioral
        组合理论（Shefrin 和 Statman，2000）通过引入不同的心理账户解决了这一局限性，Chhabra 于 2005
        年将其转化为底线与上限并存的财富分配框架。
      </P>
      <P>
        Das、Markowitz、Scheid 和 Statman 于 2010
        年证明了心理账户配置与均值方差效率的相容性，证实了由若干个目标特定子组合构成的总组合依然可以位于全局有效前沿上，这为本文开发的多账户资产配置架构提供了坚实的理论依据。
      </P>

      <SubHeading n="2.2" title="资产负债驱动投资、资产负债管理与免疫" />
      <P>
        当家庭财富规划目标被正式界定为多期负债时，其分析框架便与养老金管理中使用的资产负债驱动型投资（LDI）和免疫模型相一致。Redington
        于 1952 年确立了资产负债久期匹配的基本原理，以免疫组合应对利率冲击。Sharpe 和 Tint 于 1990
        年将均值方差优化推广至盈余管理框架，在目标函数中正式引入了负债向量。Leibowitz、Kogelman 和
        Bader 于 1992 年通过引入显性缺口约束进一步扩展了盈余优化。
      </P>
      <P>
        对于临近到期、确定性较高的债务，采用持有至到期工具进行现金流匹配构成了解释力的前沿，而远期债务则通过滚动债券天梯进行久期免疫，随着时间推移，这些远期债务在缩短至五年视界内时将逐步转化为现金流匹配（Fong
        和 Vasicek，1984）。
      </P>

      <SubHeading n="2.3" title="折现率选择" />
      <P>
        折现率的选择依然是精算界争论的核心。尽管机会成本学派主张以投资组合的预期收益率对负债进行折现（Pfau
        和
        Kitces，2014），但资产负债匹配学派则认为必须采用与负债流相匹配的无风险工具收益率进行折现（Mindlin，2009）。本研究将折现率设定为一个显性的决策变量，并报告了在不同折现率区间下的资金覆盖率。
      </P>

      <SubHeading n="2.4" title="短缺风险、安全第一与蒙特卡洛模拟" />
      <P>
        此外，由于资产组合收益率是随机的，资金覆盖率本身也是一个随机变量。Roy 于 1952 年和 Telser 于
        1955
        年提出的安全第一优化模型旨在最小化财富跌破关键生存边界的概率。现代财务规划主要通过蒙特卡洛模拟来实现这一风险度量（Bengen，1994），Frank
        和 Blanchett 于 2010
        年则倡导引入关注损失幅度的度量指标，例如目标达成比例，从而提供更丰富的跨期偿付能力风险评估。
      </P>

      <SectionHeading n="3" title="数学模型与问题重构" id="problem" />
      <P>
        我们在离散的年度网格 <KatexInline tex="t = 0, 1, \dots, T" /> 上对家庭规划视界进行建模，其中{' '}
        <KatexInline tex="t=0" /> 代表当前初始期（2026 年），
        <KatexInline tex="T" /> 代表教育支出结束的最终期（2045 年，即 <KatexInline tex="T=19" />
        ）。设 <KatexInline tex="K" /> 为教育债务组成部分的集合，每个组成部分{' '}
        <KatexInline tex="k \in K" /> 在特定的时间子集 <KatexInline tex="T_k" />{' '}
        内处于活跃支付状态。设 <KatexInline tex="\ell_{k,0}" /> 代表组成部分 <KatexInline tex="k" />{' '}
        在基准年份的实际年度成本，
        <KatexInline tex="g_k" /> 代表该组成部分特有的教育通货膨胀上升率。
      </P>
      <P>
        家庭在 <KatexInline tex="t=0" /> 时期持有初始专用资产 <KatexInline tex="A_0" />
        ，并承诺在每期期初以先付年金形式投入年度储蓄 <KatexInline tex="C_t" />
        。资产配置由一个随时间动态调整的权重向量 <KatexInline tex="w(t)" /> 决定，资产收益率由联合矩{' '}
        <KatexInline tex="(\mu, \Sigma)" />{' '}
        表征。本文的决策问题在于一致地估值具有明确时点的负债流，将其与专用资产进行比较，识别弥补缺口所需的储蓄额，并检验该计划能否经受随机收益率和成本路径的冲击。
      </P>

      <SectionHeading n="4" title="多账户配置与资产负债匹配" id="methodology" />
      <SubHeading n="4.1" title="负债现金流天梯、现值与资金覆盖率" />
      <P>
        我们将教育名义负债构造为逐组成部分、逐年度展开的负债天梯，而非单一未来到期的总额。每年的现金流按照对应组成部分的通货膨胀率递增，并根据相应期限折现：
      </P>
      <Equation
        tex="L_t = \sum_{k \in K} \ell_{k,0}\,(1+g_k)^{t}\,\mathbf{1}\!\left[t \in T_k\right]"
        label="(1)"
      />
      <Equation tex="PV_0(L) = \sum_{t=0}^{T} \frac{L_t}{(1+r_d)^{t}}" label="(2)" />
      <P>
        其中 <KatexInline tex="r_d" />{' '}
        可以表示为单一折现率，也可以表示为各期限对应的折现率期限结构。遵循
        Sharpe-Tint（1990）的盈余优化框架，家庭盈余和资金覆盖率以剩余负债流为基准定义，负债感知型资产配置目标则最大化组合盈余的预期效用：
      </P>
      <Equation tex="FR_0 = \frac{A_0}{PV_0(L)}, \qquad S_0 = A_0 - PV_0(L)" label="(3)" />
      <Equation
        tex="\max_{w}\; \mathbb{E}[Z] - \frac{\lambda}{2}\,\mathrm{Var}(Z), \qquad Z = R_A - k\,\frac{L_0}{A_0}\,R_L"
        label="(4)"
      />
      <P>
        可退还学校债券被建模为本金现金流出以及赎回时的等额名义退款。在 <KatexInline tex="t=0" />{' '}
        处，其经济成本是被锁定资本的机会成本现值，而不是存款的全部面值：
      </P>
      <Equation
        tex="\text{Cost}^{\text{deb}}_0 = D - \frac{D}{(1+r_d)^{\,t_{\text{redeem}}}}"
        label="(5)"
      />

      <SubHeading n="4.2" title="资产配置：双账户与目标年限滑行路径" />
      <P>
        我们摒弃了同质化资产池的假设，代之以多账户、基于目标时间视界的滑行路径配置框架。家庭专用资产被细分为两个完全独立的、与负债币种相匹配的子账户，这符合
        Das 等人（2010）关于独立子组合优化有效性的论述。子账户 A
        专用于支付中等和初等教育开支，这些开支以本地货币计价，且目前正处于或即将进入提取阶段。子账户
        B 则专用于远期的高等教育支出，这部分支出以外币计价且负债久期较长。
      </P>
      <TableCaption n={1} caption="用于约束多账户随机引擎的目标年限滑行路径配置表。" />
      <GlideScheduleTable />
      <Figure
        n={2}
        caption="双账户滑行路径。远期大学资产在早期保留较高风险资产敞口，并随着入学时间临近逐步去风险化；近期中小学支出则以负债匹配为核心。"
      >
        <GlidePathFigure />
      </Figure>
      <TableCaption n={2} caption="两个相互隔离且与币种匹配的子账户（Das 等，2010）。" />
      <SleeveTable />
      <P>
        动态资产配置的滑行路径基于长期资本市场假设进行校准，并根据距离目标的剩余年限划分为六个不同阶段。近期支出（零至五年内）采用持有至到期的国债和高评级企业债进行现金流匹配，以消除再投资风险和市值重估风险。远期支出则使用滚动债券天梯进行久期匹配，当各期限资产逐步缩短至五年边界时，其将自动进入现金流匹配账户。通胀链接债券和权益资产构成应对非预期教育服务通胀的主要对冲工具。
      </P>

      <SubHeading n="4.3" title="储蓄可行性：所需储蓄与可负担储蓄" />
      <P>
        折现可以识别所需的资本缺口，但不能说明家庭是否真的能够承受相应的储蓄路径。设资金缺口为{' '}
        <KatexInline tex="G = PV_0(L) - A_0" />
        。以 <KatexInline tex="N" />{' '}
        年先付年金形式弥补该缺口所需的等额贡献额，以及相应的可行性指数定义如下：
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
        其中 <KatexInline tex="\varphi \geq 1" />{' '}
        表明该储蓄路径具备可行性。这一指标将精算估值转化为跨期预算约束，使数学上所需的贡献额与现实中可负担的贡献额之间的差异显性化。
      </P>
      <Figure
        n={3}
        caption={`所需年度储蓄与可负担年度储蓄。基础情景下等额储蓄需求为 ${fmtK(EDUCATION_FEASIBILITY.requiredLevel)}/年，低于示例可负担储蓄能力 ${fmtK(EDUCATION_FEASIBILITY.affordable)}/年（φ ≈ ${EDUCATION_FEASIBILITY.phi.toFixed(2)}）；但若纳入债券资金占用成本，所需储蓄上升至 ${fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)}/年，此时 φ 下降至 ${EDUCATION_FEASIBILITY.phiDebenture.toFixed(2)}，在该储蓄能力下不可行。`}
      >
        <FeasibilityFigure />
      </Figure>

      <SubHeading n="4.4" title="随机引擎：滑行路径联动的蒙特卡洛模拟" />
      <P>
        由于确定性贡献额是在预期收益率下计算的，它可能掩盖重大的路径依赖风险。因此，我们使用与滑行路径联动的蒙特卡洛路径模拟资金覆盖率分布。对于每一条路径{' '}
        <KatexInline tex="j" /> 和每一年 <KatexInline tex="t" />
        ，财富在无借贷约束下演化，资产权重 <KatexInline tex="w(t)" /> 遵循滑行路径：
      </P>
      <Equation
        tex="W^{(j)}_{t+1} = \bigl(W^{(j)}_t + C_t - L^{(j)}_t\bigr)\bigl(1 + w(t)^{\top} r^{(j)}_{t+1}\bigr)"
        label="(8)"
      />
      <P>我们报告所有教育债务均能被全额支付的概率，并同时报告具有损失幅度信息的目标完成比例：</P>
      <Equation
        tex="P_{\text{succ}} = \frac{1}{M}\sum_{j=1}^{M}\mathbf{1}\!\left[\min_{t}\bigl(W^{(j)}_t + C_t - L^{(j)}_t\bigr) \geq 0\right]"
        label="(9)"
      />
      <Equation
        tex="GC = \frac{1}{M}\sum_{j=1}^{M}\frac{\sum_t \text{paid}^{(j)}_t}{\sum_t L^{(j)}_t}, \qquad H \leq \mu_P - z_\alpha\,\sigma_P"
        label="(10)"
      />
      <P>
        成功概率定义为在全部规划期内没有发生任何教育支付违约的路径比例。目标完成比例则报告所有路径中已支付债务占总债务的平均比例，从而将短缺严重程度与二元的成功或失败结果区分开来。
      </P>

      <SubHeading n="4.5" title="动态调整：资金覆盖率安全警戒线" />
      <P>
        教育资金规划不是一次性计算。每一年都需要根据剩余负债流重新计算资金覆盖率，并与动态警戒线进行比较：
      </P>
      <Equation
        tex="FR_t = \frac{W_t}{PV_t\!\left(L_{\geq t}\right)}, \qquad [FR_{\text{low}},\; FR_{\text{high}}]"
        label="(11)"
      />
      <P>
        若 <KatexInline tex="FR_t" />{' '}
        低于下限警戒线，家庭应提高贡献额；若资金覆盖率高于上限警戒线，投资组合可以进一步去风险化，或适度调降未来贡献额。该警戒线机制将静态储蓄计划转化为家庭偿付能力风险的自适应控制工具。
      </P>

      <SubHeading n="4.6" title="超越储蓄率本身" />
      <P>
        完整的教育资金计划还必须认识到，主要收入创造者未来的储蓄能力本身是一种类债券的人力资本资产。因此，教育目标不仅需要投资治理，也需要保障规划：为不可推迟的付款保留流动性，为不利市场环境设置贡献额警戒线，并以剩余教育债务现值为基准配置相应保险。
      </P>

      <SectionHeading n="5" title="实证应用：香港跨国移居家庭案例" id="worked-example" />
      <P>
        我们将该多期分析框架应用于一个典型的香港家庭。该家庭计划资助两名子女完成本地国际学校（K-12）以及美国顶尖高等教育，实证模拟视界自
        2026 年延伸至 2045 年。长子于 2026 年进入小学，于 2038 年完成中学学业，并在 2039 年至 2042
        年期间接受大学教育。次子较长子年轻三岁，其大学阶段对应 2042 年至 2045 年。
      </P>

      <SubHeading n="5.1" title="参数校准与成本锚定" />
      <P>
        中小学学费标准锚定香港国际学校（HKIS）官方公布的 2026 至 2027
        学年收费表，学费通货膨胀率设定为每年 4%。高等教育开支锚定 College
        Board（2025）公布的美国大学平均就读成本数据，初始年度成本设定为 65,470 美元（在 7.75 至 7.85
        的联系汇率制下等值于 510,666 港币），大学通货膨胀率设定为每年 5%。可退还学校债券本金设定为
        300 万港币，锁定年限为十五年且不支付利息。
      </P>

      <SubHeading n="5.2" title="传统单期折现模型的评估结果（94% 的不实幻觉）" />
      <P>
        传统模型将未来多期的负债流简单压缩为 2038 年单一到期节点的 {fmtM(EDUCATION_NAIVE.target)}{' '}
        总债务，并以 4.5% 的固定投资组合预期收益率进行折现：
      </P>
      <Equation
        tex="PV^{\text{naive}}_0 = \frac{17.4}{(1.045)^{12}} \approx \text{HK\$10.26M}, \qquad FR^{\text{naive}}_0 = \frac{9.6}{10.26} \approx 93.6\%"
        label="(12)"
      />
      <P>
        与其配套的偿债基金计算得出，家庭每年仅需定额储蓄约 {fmtK(EDUCATION_NAIVE.requiredAnnual)}
        。高达 94%
        的资金覆盖率极易向家庭传达目标已近乎达成的虚假安全感，并建议其立即对资产组合进行大幅度去风险化。
      </P>

      <SubHeading n="5.3" title="多期资产负债天梯的精算结果" />
      <P>
        将家庭负债流恢复为真实的、具有明确时序特征的债务天梯后，名义总支出共计{' '}
        {fmtM(EDUCATION_HONEST.realNominalLiability)}
        （不含可退还学校债券本金）。在 4.5% 的折现率下，该负债流的真实当前价值为{' '}
        {fmtM(EDUCATION_HONEST.realPresentValue)}，导致实际资金覆盖率下降至{' '}
        {pct1(EDUCATION_HONEST.honestFundedRatio)}
        。这一真实的精算模型揭示了传统单期折现模型无法呈现的两个核心财务现实：规模最大的现金流支出均发生在
        2038 年之后，且 2042 年的双重入学阶段形成了高度集中的流动性压力。
      </P>
      <Figure
        n={1}
        caption={`2026 至 2045 年年度名义教育现金流流出（基础情景，港币；不含可退还债券）。浅色代表港币中小学现金流，中色代表美元大学现金流，深色代表 ${EDUCATION_HONEST.peakYear} 年两名子女大学阶段重叠形成的峰值。`}
      >
        <LiabilityLadderFigure />
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-serif text-[12px] text-muted-foreground">
          <Swatch className="bg-surface-strong" label="港币（K-12）" />
          <Swatch className="bg-zinc-500" label="美元（大学）" />
          <Swatch className="bg-inverse" label={`峰值 ${EDUCATION_HONEST.peakYear}`} />
        </div>
      </Figure>
      <TableCaption
        n={3}
        caption="真实逐年名义现金流天梯（基础情景，港币），不含可退还学校债券。"
      />
      <CashflowLadderTable />

      <SubHeading n="5.4" title="敏感性分析与多重情景模拟" />
      <P>
        资金覆盖率对折现率的选定和高等教育路径的改变表现出高度的敏感性。较低且更符合负债匹配原则的折现率会提高近似确定且受通胀影响的学费流现值，并降低资金覆盖率。下表展示了不同折现率与成本路径下的资金覆盖率。
      </P>
      <TableCaption n={3} caption="基础情景与高成本路径下的资金覆盖率敏感性矩阵。" />
      <DiscountSensitivityTable />

      <SubHeading n="5.5" title="债券机会成本修正" />
      <P>
        将名义金额为 {fmtM(EDUCATION_DEBENTURE.face)}
        的学校债券直接计入当期消费成本是一种重复计数的精算错误。在正确的精算框架下，该债券被建模为一笔持有期为十五年的无息存款，其在初始期{' '}
        <KatexInline tex="t=0" /> 处的实际经济成本仅为其机会成本。在 4.5%
        的折现率下，该资本占用机会成本现值为 {fmtM(EDUCATION_DEBENTURE.opportunityCost)}
        。在计入这一资本占用成本后，基础情景下的实际资金覆盖率修正为{' '}
        {pct1(EDUCATION_DEBENTURE.fundedRatioBase)}，高成本情景下则修正为{' '}
        {pct1(EDUCATION_DEBENTURE.fundedRatioElite)}。
      </P>

      <SubHeading n="5.6" title="储蓄可行性与预算约束分析" />
      <P>
        在多期基础情景负债天梯下，为了弥补 {fmtM(EDUCATION_FEASIBILITY.gap)}{' '}
        的真实资金缺口，家庭每年需定额储蓄 {fmtK(EDUCATION_FEASIBILITY.requiredLevel)}
        ，这是传统单期折现模型估值（{fmtK(EDUCATION_NAIVE.requiredAnnual)}
        ）的两倍以上。若将学校债券的机会成本纳入考量，年度所需储蓄将攀升至{' '}
        {fmtK(EDUCATION_FEASIBILITY.requiredInclDebenture)}
        。如果家庭的实际最大年度可储蓄能力限制在 {fmtK(EDUCATION_FEASIBILITY.affordable)}
        ，则在真实计入债券资金占用后，可行性指数将低于一，说明该路径在结构上不可行。
      </P>

      <SubHeading n="5.7" title="随机模拟与违约风险度量" />
      <P>
        为了定量评估投资收益率序列风险与通货膨胀波动的联合冲击，我们运行了滑行路径联动的蒙特卡洛随机模拟（共运行{' '}
        {EDUCATION_HONEST.monteCarloPaths.toLocaleString('en-US')}{' '}
        条独立路径，通过设定随机数种子以确保可复制性）。模拟跟踪了无借贷约束下的财富积累过程，其中资产收益率随跨期滑行配置路径动态更新，教育支出承受随机成本冲击。只有当一条路径在
        2026 至 2045
        年的整个规划视界内始终保持专用财富大于零、且全额支付所有教育债务时，该路径才被界定为成功。
      </P>

      <SubHeading n="5.8" title="蒙特卡洛结果" />
      <P>
        随机模拟结果表明，即使家庭满足确定性精算模型下看似完全覆盖的{' '}
        {fmtK(EDUCATION_HONEST.requiredLevelContribution)}{' '}
        年储蓄目标，在实际面临的随机市场环境中，仍有较大比例路径会发生支付违约。这一高违约率源于确定性模型对均值预期收益率的滥用，而忽略了资产流出在时间上的高度后置性。财富路径的分位数扇形图如下。
      </P>
      <Figure
        n={4}
        caption={`在确定性模型所要求的 ${fmtK(EDUCATION_HONEST.requiredLevelContribution)}/年贡献额下，无借贷财富路径的 P10/P50/P90 分位扇形图。资产池在贡献期上升，并在 2039 至 2045 年大学阶段被提取；只有 ${pct0(EDUCATION_HONEST.successAtRequired)} 的路径能够支付全部账单。`}
      >
        <MonteCarloFanFigure />
      </Figure>
      <TableCaption
        n={5}
        caption="滑行路径联动蒙特卡洛模拟结果（按贡献水平，基础情景负债天梯）。"
      />
      <StochasticTable />
      <P>
        在每年 {fmtK(EDUCATION_HONEST.requiredLevelContribution)}
        的贡献水平下，计划仅在 {pct1(EDUCATION_HONEST.successAtRequired)}
        的模拟路径中成功。若要将偿付成功率提升至 80% 和 90%
        的稳健区间，家庭的年度等额储蓄必须分别提高至约 {fmtK(EDUCATION_HONEST.contributionFor80)} 和{' '}
        {fmtK(EDUCATION_HONEST.contributionFor90)}。
      </P>

      <SubHeading n="5.9" title="方法差异小结" />
      <P>
        两种方法并非边际分歧，而是在家庭是否存在偿付能力问题这一核心判断上产生了根本差异。传统模型认为目标已基本达成；多期负债模型则显示，该教育目标需要显著更高的年度贡献、对可退还债券的显性经济处理，以及围绕
        2042 年双重入学流动性峰值的随机治理机制。
      </P>
      <TableCaption n={6} caption="传统单期折现现金流模型与本文资产负债驱动方法的对比。" />
      <ContrastTable />

      <SectionHeading n="6" title="讨论与政策启示" id="discussion" />
      <SubHeading n="6.1" title="差异真正说明了什么" />
      <P>
        资金覆盖率从传统模型的 94%
        骤降至调整后的多期比例，并非主要源于对资本市场走势的不同预测，而是负债结构建模差异的直接体现。从数学本质上看，将多期具有离散时序特征的债务流压缩为单一终端节点，必然会引入系统性的视界截断偏差。这一偏差的规模与债务流的久期和分布偏度呈正相关。当大额支出高度集中于规划视界的后半段时，这种截断偏差将表现得尤为剧烈。
      </P>

      <SubHeading n="6.2" title="动态资金覆盖率警戒线" />
      <P>
        家庭财富规划必须超越传统的静态储蓄目标。第一层治理机制是反馈控制算法，当家庭的实际资金覆盖率偏离预先设定的上限或下限阈值时，自动触发预先承诺的储蓄额度调整，例如正负
        20% 的区间。
      </P>
      <Figure
        n={5}
        caption="资金覆盖率随时间变化的警戒线机制。围绕初始资金覆盖率设置正负 20% 的区间，低于下限时提高贡献额，高于上限时去风险化或降低贡献额；位于区间内部时仅进行生活成本调整（Guyton 和 Klinger，2006）。"
      >
        <GuardrailFigure />
      </Figure>

      <SubHeading n="6.3" title="人力资本与制度执行" />
      <P>
        第二层治理机制是人力资本对冲。家庭主要收入来源的未来储蓄能力在经济学属性上等同于一种债券资产，因此，家庭应配置足额的定期寿险，其保额应与未偿教育负债的净现值相匹配。第三层执行机制是制度性费用优化。考虑到香港不具备类似美国
        529
        计划的专门教育免税储蓄工具，亦不存在资本利得税，家庭资产积累的核心执行杠杆在于费用最小化，并谨慎避免管理费高昂的投连险等高佣金、低透明度产品。
      </P>

      <SubHeading n="6.4" title="诚实传达不确定性" />
      <P>
        教育资金充足性应被表达为概率分布，而非单一静态指标。蒙特卡洛成功概率、目标完成比例、折现率敏感性以及贡献额警戒线分别揭示偿付风险的不同维度。它们共同降低了单一确定性资金覆盖率所带来的虚假精确性。
      </P>

      <SectionHeading n="7" title="结论" id="conclusion" />
      <P>
        本研究在资产负债驱动投资框架下，为家庭跨期教育负债构建了一个数学上自洽、多期匹配的决策优化模型。研究表明，传统的单期折现现金流模型在评估家庭债务现值、储蓄可行性以及对冲跨期现金流错配风险时存在系统性的方法论偏误。通过引入具有明确时间序列的教育负债天梯，家庭可以前瞻性地识别出中长期的重大流动性压力节点（如
        2042
        年的双重入学峰值），并在此基础上制定出具备随机稳健性的跨期资产配置策略。归根结底，由于资本市场的跨期波动无法被完全消灭，家庭财务的长期偿付能力是一个需要进行自适应管理的随机分布，而非一个可以进行静态汇报的孤立数字。
      </P>

      <h2
        id="references"
        className="mt-24 scroll-mt-28 text-center font-serif text-[20px] font-normal italic leading-tight text-strong md:mt-28"
      >
        参考文献
      </h2>
      <ol className="mt-4 space-y-3">
        {EDUCATION_REFERENCES.map((reference) => (
          <ReferenceItem
            key={`${reference.authors}-${reference.year}-${reference.title}`}
            reference={reference}
          />
        ))}
      </ol>
    </div>
  )
}

export function EducationMethodology({
  language = 'en',
}: {
  language?: EducationMethodologyLanguage
}) {
  return language === 'cn' ? <EducationMethodologyCn /> : <EducationMethodologyEn />
}
