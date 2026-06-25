/**
 * Education funding methodology exhibit — the paper-faithful showcase that
 * replaces the scrapped single-bullet education vignette. Source of truth:
 * docs/research/2026-06-20-education-funding-methodology/PAPER-draft-v3.md
 * (§4 methodology, §5 worked example) and STAGE1-research-synthesis.md (§1–§2).
 *
 * Thesis: an education goal is a dated, escalating, multi-currency liability and
 * should be modeled as one — a liability ladder, a two-sleeve glide path, a
 * required-vs-affordable feasibility layer, a glide-path-conditioned Monte Carlo,
 * and funded-ratio guardrails. Swiss-minimal zinc grayscale; KaTeX restyled to
 * inherit; semantic red/green avoided. All figures are audited-script output.
 */

import { cn } from '@/lib/utils'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import {
  EDUCATION_BASE_LIABILITY,
  EDUCATION_BEYOND_SAVINGS,
  EDUCATION_EQUATIONS,
  EDUCATION_FEASIBILITY,
  EDUCATION_FOUNDATIONS,
  EDUCATION_GLIDE_PATH,
  EDUCATION_HONEST,
  EDUCATION_HONEST_PATHS,
  EDUCATION_PROVENANCE,
  EDUCATION_SLEEVES,
  splitEducationLiabilityByCurrency,
} from './educationCapitalModel'
import { ScrollReveal } from './motion'

// ---------------------------------------------------------------------------
// Formatters — tabular-nums HKD throughout.
// ---------------------------------------------------------------------------

const fmtM = (value: number) => `${(value / 1_000_000).toFixed(2)}M HKD`
const fmtK = (value: number) => `${Math.round(value / 1_000)}k HKD`
const pct = (value: number) => `${(value * 100).toFixed(1)}%`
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

function KatexBlock({ tex, className }: { tex: string; className?: string }) {
  const html = katex.renderToString(tex, { throwOnError: false, displayMode: true })
  return (
    <div
      className={cn(
        'overflow-x-auto py-0.5 text-left text-[15px] leading-none text-zinc-700 [&_.katex-display]:my-0 [&_.katex-display]:text-left [&_.katex]:text-inherit',
        className
      )}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX-generated markup from controlled formula strings.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

// ---------------------------------------------------------------------------
// Figure 01 — Liability cash-flow ladder (per-year nominal outflow bars).
// ---------------------------------------------------------------------------

function LiabilityLadderFigure() {
  const years = Object.keys(EDUCATION_BASE_LIABILITY)
    .map(Number)
    .sort((a, b) => a - b)
  const max = Math.max(...years.map((y) => EDUCATION_BASE_LIABILITY[y]))
  const W = 360
  const H = 156
  const padT = 10
  const padB = 22
  const gap = 3
  const barW = (W - (years.length - 1) * gap) / years.length
  const plotH = H - padT - padB
  const labelYears = new Set([2026, 2038, 2042, 2045])

  return (
    <FigureFrame
      label="Multi-Currency Outflow · 2026–2045"
      caption={
        <div className="flex flex-col gap-1.5">
          <div>Peak 2042 — both children in university simultaneously</div>
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-zinc-400">
            <Swatch className="bg-zinc-300" label="HKD (K-12)" />
            <Swatch className="bg-zinc-500" label="USD (University)" />
            <Swatch className="bg-zinc-800" label="Peak 2042 (Both)" />
          </div>
        </div>
      }
    >
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Liability ladder">
        {years.map((year, i) => {
          const totalVal = EDUCATION_BASE_LIABILITY[year]
          const x = i * (barW + gap)
          const isPeak = year === EDUCATION_HONEST.peakYear
          const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(year, totalVal)
          const hkdHeight = (hkdVal / max) * plotH
          const usdHeight = (usdVal / max) * plotH

          return (
            <g key={year}>
              {/* Bottom portion: HKD (K-12) */}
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
              {/* Top portion: USD (University) */}
              {usdVal > 0 && (
                <rect
                  x={x}
                  y={padT + plotH - hkdHeight - usdHeight}
                  width={barW}
                  height={usdHeight}
                  rx={1}
                  className={isPeak ? 'fill-zinc-800' : 'fill-zinc-500'}
                />
              )}
              {labelYears.has(year) ? (
                <text
                  x={x + barW / 2}
                  y={H - 7}
                  textAnchor="middle"
                  className={cn('fill-zinc-400 text-[8px]', isPeak && 'fill-zinc-700')}
                >
                  {`'${String(year).slice(2)}`}
                </text>
              ) : null}
            </g>
          )
        })}
      </svg>
    </FigureFrame>
  )
}

// ---------------------------------------------------------------------------
// Figure 02 — Two-sleeve glide path (equity → bond → cash stacked area).
// ---------------------------------------------------------------------------

function GlidePathFigure() {
  const stages = EDUCATION_GLIDE_PATH
  const W = 360
  const H = 156
  const padT = 8
  const padB = 22
  const plotH = H - padT - padB
  const xAt = (i: number) => (i / (stages.length - 1)) * W
  const yAt = (v: number) => padT + plotH - (v / 100) * plotH

  // Stacked from bottom: equity, bond, cash.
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
    <FigureFrame
      label="Allocation by years-to-goal"
      caption="Sleeve A near-term · Sleeve B long-horizon"
    >
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Glide path">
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
            y={H - 7}
            textAnchor={i === 0 ? 'start' : i === stages.length - 1 ? 'end' : 'middle'}
            className="fill-zinc-400 text-[8px]"
          >
            {s.yearsToGoal}
          </text>
        ))}
      </svg>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[10px] tracking-tight text-zinc-500">
        <Swatch className="bg-zinc-700" label="Equity" />
        <Swatch className="bg-zinc-400" label="Bond" />
        <Swatch className="bg-zinc-200" label="Cash" />
      </div>
    </FigureFrame>
  )
}

function LiabilityLadderEvidence() {
  const sourceRows = [
    {
      label: 'Method basis',
      value:
        'PAPER §2.2 and §4.1 use LDI / ALM: value the education goal as a dated liability stream, then report funded status as assets divided by the present value of that stream.',
    },
    {
      label: 'Theory source',
      value:
        'Sharpe & Tint 1990 supplies the surplus frame: the portfolio is judged against the liability, not as a standalone return target. BlackRock LDI and the SOA LDI Benchmark Model support cash-flow matching for near-certain payments.',
    },
    {
      label: 'Data source',
      value:
        'PAPER §5.1 and worked_example_cashflows.py use HKIS 2026-27 tuition plus levy, College Board 2025 US private nonprofit COA, HKIS / sector fee-increase history, and JPMorgan College Planning Essentials for university inflation.',
    },
  ]

  const calculationRows = [
    {
      step: 'Build annual bills',
      calculation: 'Two children: HKIS 2026-2041, US university 2039-2045',
      result: `${EDUCATION_HONEST.horizonStart}-${EDUCATION_HONEST.horizonEnd}`,
    },
    {
      step: 'Escalate costs',
      calculation: 'HKIS at 4% per year; university at 5% per year',
      result: 'component-specific',
    },
    {
      step: 'Sum nominal ladder',
      calculation: 'Sum every annual outflow, excluding refundable debenture principal',
      result: fmtM(EDUCATION_HONEST.realNominalLiability),
    },
    {
      step: 'Discount by date',
      calculation: `PV0(L) = sum Lt / (1 + ${pct(EDUCATION_HONEST.discountRate)})^t`,
      result: fmtM(EDUCATION_HONEST.realPresentValue),
    },
    {
      step: 'Compare funded status',
      calculation: `${fmtM(EDUCATION_HONEST.earmarked)} / ${fmtM(
        EDUCATION_HONEST.realPresentValue
      )}`,
      result: pct(EDUCATION_HONEST.honestFundedRatio),
    },
    {
      step: 'Find liquidity peak',
      calculation: 'Both children in university in the same calendar year',
      result: `${fmtM(EDUCATION_HONEST.peakOutflowBase)} in ${EDUCATION_HONEST.peakYear}`,
    },
  ]

  return (
    <div className="mt-5 border-t border-zinc-100 pt-4">
      <div className="grid gap-3 text-[11px] leading-[1.45] tracking-tight text-zinc-500">
        {sourceRows.map((row) => (
          <div key={row.label} className="grid gap-1.5 sm:grid-cols-[150px_minmax(0,1fr)]">
            <div className="font-medium text-zinc-800">{row.label}</div>
            <div>{row.value}</div>
          </div>
        ))}
      </div>

      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[560px] border-collapse text-[10px] tracking-tight">
          <thead>
            <tr className="border-b border-zinc-100 text-left text-zinc-400">
              <th className="py-1.5 pr-3 font-medium">Step</th>
              <th className="py-1.5 pr-3 font-medium">Calculation</th>
              <th className="py-1.5 text-right font-medium">Output</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {calculationRows.map((row) => (
              <tr key={row.step}>
                <td className="py-1.5 pr-3 font-medium text-zinc-800">{row.step}</td>
                <td className="py-1.5 pr-3 text-zinc-500">{row.calculation}</td>
                <td className="py-1.5 text-right tabular-nums text-zinc-800">{row.result}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function AssetAllocationEvidence() {
  const sourceRows = [
    {
      label: 'Capital-market assumptions',
      value:
        'JPMorgan 2026 LTCMA and Vanguard VCMM Mar-2026 provide the equity, bond, and cash return range; the range stays visible because the houses diverge on US equity by about 2pp.',
    },
    {
      label: 'Glide-path structure',
      value:
        'Vanguard target-enrollment / 529 methodology and current 529 practice de-risk as enrollment approaches, because tuition dates cannot be deferred after a late market drawdown.',
    },
    {
      label: 'Portfolio architecture',
      value:
        'Das et al. 2010 licenses separate goal sleeves; Arnott and Estrada are kept as the warning that declining-equity glides are contested, so this is a liability-matching choice, not a guaranteed theorem.',
    },
  ]

  return (
    <div className="mt-5 border-t border-zinc-100 pt-4">
      <div className="grid gap-3 text-[11px] leading-[1.45] tracking-tight text-zinc-500">
        {sourceRows.map((row) => (
          <div key={row.label} className="grid gap-1.5 sm:grid-cols-[150px_minmax(0,1fr)]">
            <div className="font-medium text-zinc-800">{row.label}</div>
            <div>{row.value}</div>
          </div>
        ))}
      </div>

      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[520px] border-collapse text-[10px] tracking-tight">
          <thead>
            <tr className="border-b border-zinc-100 text-left text-zinc-400">
              <th className="py-1.5 pr-3 font-medium">Years</th>
              <th className="py-1.5 pr-3 font-medium">Equity / bond / cash</th>
              <th className="py-1.5 pr-3 font-medium">Research μ range</th>
              <th className="py-1.5 text-right font-medium">Engine μ / σ</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {EDUCATION_GLIDE_PATH.map((stage) => (
              <tr key={stage.yearsToGoal}>
                <td className="py-1.5 pr-3 font-medium tabular-nums text-zinc-800">
                  {stage.yearsToGoal}
                </td>
                <td className="py-1.5 pr-3 tabular-nums text-zinc-500">
                  {stage.equity}% / {stage.bond}% / {stage.cash}%
                </td>
                <td className="py-1.5 pr-3 tabular-nums text-zinc-600">{stage.mu}</td>
                <td className="py-1.5 text-right tabular-nums text-zinc-800">
                  {pctSmart(stage.engineMu)} / {pctSmart(stage.engineSigma)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Figure 03 — Required vs affordable contribution bars + feasibility index.
// ---------------------------------------------------------------------------

function FeasibilityFigure() {
  const { requiredLevel, requiredGrowing, affordable, phi } = EDUCATION_FEASIBILITY
  const bars = [
    { label: 'Required (level)', value: requiredLevel, className: 'bg-zinc-800' },
    { label: 'Required (growing)', value: requiredGrowing, className: 'bg-zinc-500' },
    { label: 'Affordable', value: affordable, className: 'bg-zinc-300' },
  ]
  const max = Math.max(...bars.map((b) => b.value))

  return (
    <FigureFrame
      label="Contribution per year"
      caption={
        <>
          Feasibility index <KatexInline tex="\varphi" /> = {phi.toFixed(2)}
        </>
      }
    >
      <div className="space-y-3">
        {bars.map((bar) => (
          <div key={bar.label}>
            <div className="flex items-baseline justify-between text-[11px] tracking-tight">
              <span className="text-zinc-500">{bar.label}</span>
              <span className="tabular-nums font-medium text-zinc-900">{fmtK(bar.value)}/yr</span>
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
    </FigureFrame>
  )
}

// ---------------------------------------------------------------------------
// Figure 04 — Glide-path Monte Carlo percentile fan (P10 / P50 / P90).
// ---------------------------------------------------------------------------

function MonteCarloFanFigure() {
  const points = EDUCATION_HONEST_PATHS
  const W = 360
  const H = 156
  const padT = 10
  const padB = 22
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
    <FigureFrame
      label="No-borrow pool · P10 / P50 / P90"
      caption={`${pct0(EDUCATION_HONEST.successAtRequired)} of paths clear every bill`}
    >
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Monte Carlo fan">
        <path d={band} className="fill-zinc-200" />
        <path d={line('p90')} className="stroke-zinc-400" fill="none" strokeWidth={1.2} />
        <path d={line('p10')} className="stroke-zinc-400" fill="none" strokeWidth={1.2} />
        <path d={line('p50')} className="stroke-zinc-800" fill="none" strokeWidth={2} />
        {points.map((p, i) =>
          labelYears.has(p.year) ? (
            <text
              key={p.year}
              x={xAt(i)}
              y={H - 7}
              textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}
              className="fill-zinc-400 text-[8px]"
            >
              {`'${String(p.year).slice(2)}`}
            </text>
          ) : null
        )}
      </svg>
    </FigureFrame>
  )
}

// ---------------------------------------------------------------------------
// Figure 05 — Funded-ratio guardrail band (±20% trigger zones + actions).
// ---------------------------------------------------------------------------

// Schematic FR_t path (Guyton–Klinger illustration): starts ~0.84, dips below
// the lower guardrail (→ raise), recovers into the band (→ COLA), then rises
// above the upper guardrail (→ de-risk). Illustrative of the controller logic.
const GUARDRAIL_FR = [0.84, 0.8, 0.74, 0.71, 0.78, 0.86, 0.9, 0.95, 1.02, 0.99]
const FR_CENTER = 0.84
const FR_BAND = 0.2

function GuardrailFigure() {
  const W = 360
  const H = 156
  const padT = 10
  const padB = 22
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
    <FigureFrame
      label="Funded ratio over time"
      caption="±20% trigger band · ±10% contribution step"
    >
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
        <path d={frLine} className="stroke-zinc-800" fill="none" strokeWidth={2} />
        <text x={4} y={yAt(hi) - 4} className="fill-zinc-400 text-[8px]">
          de-risk above
        </text>
        <text x={4} y={yAt(lo) + 11} className="fill-zinc-400 text-[8px]">
          raise below
        </text>
      </svg>
      <div className="mt-1 flex justify-between text-[10px] tracking-tight text-zinc-400">
        <span>Raise</span>
        <span>COLA only</span>
        <span>De-risk</span>
      </div>
    </FigureFrame>
  )
}

// ---------------------------------------------------------------------------
// Shared figure scaffolding.
// ---------------------------------------------------------------------------

function FigureFrame({
  label,
  caption,
  children,
}: {
  label: string
  caption: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div className="rounded-xl bg-white p-4 ring-1 ring-zinc-900/[0.06]">
      <div className="mb-2.5 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-400">
        {label}
      </div>
      {children}
      <div className="mt-2.5 text-[10px] leading-[1.5] tracking-tight text-zinc-400">{caption}</div>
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
// The five formal components — equation + figure + HK evidence stat.
// ---------------------------------------------------------------------------

type Component = {
  id: '01' | '02' | '03' | '04' | '05'
  name: string
  scholar: string
  plain: string
  evidenceValue: string
  evidenceLabel: string
  figure: () => React.ReactElement
  detail?: () => React.ReactElement
}

const COMPONENTS: Component[] = [
  {
    id: '01',
    name: 'Liability cash-flow ladder & PV target',
    scholar: 'Sharpe–Tint 1990 · LDI',
    plain:
      'Vestry will construct a detailed, year-by-year cash-flow ladder of your actual multi-currency tuition liabilities (HKD for HKIS K-12, USD for US university) from 2026 to 2045, escalated by component-specific inflation (4% for K-12, 5% for university). Guided by professional skill, this ensures every single payment is accounted for at the exact date and in the exact currency it comes due.',
    evidenceValue: pct(EDUCATION_HONEST.honestFundedRatio),
    evidenceLabel: `You have ${fmtM(EDUCATION_HONEST.earmarked)} set aside. Against the full ${fmtM(
      EDUCATION_HONEST.realPresentValue
    )} present-value tuition bill, that covers about 84% today.`,
    figure: LiabilityLadderFigure,
    detail: LiabilityLadderEvidence,
  },
  {
    id: '02',
    name: 'Asset allocation: two-sleeve glide path',
    scholar: 'Arnott · Estrada · Das et al. 2010',
    plain:
      'Vestry will segment your assets into two currency-matched, horizon-dependent sleeves (HKD sleeve for K-12, USD sleeve for university) to reduce unhedged FX risk. Sleeve A is already close to withdrawal, so it is lower-risk and cash-flow matched. Sleeve B is 13–19 years away at the base date, so it can start equity-heavy and then de-risk into bonds and cash as tuition dates approach.',
    evidenceValue: '2 sleeves',
    evidenceLabel:
      'The education money is split into two buckets: one HKD pool for K-12 bills and one USD pool for university, so each bucket can take the right amount of risk.',
    figure: GlidePathFigure,
    detail: AssetAllocationEvidence,
  },
  {
    id: '03',
    name: 'Savings feasibility: required vs affordable',
    scholar: 'Growing annuity-due',
    plain:
      'Vestry can compare the required level contribution to your actual affordable savings capacity to compute a feasibility index (φ). Guided by professional skill, if there is a gap, Vestry will show you exactly how to adjust.',
    evidenceValue: `φ ≈ ${EDUCATION_FEASIBILITY.phi.toFixed(2)}`,
    evidenceLabel: `This education goal needs about ${fmtK(EDUCATION_FEASIBILITY.requiredLevel)}/yr. You can carry about ${fmtK(
      EDUCATION_FEASIBILITY.affordable
    )}/yr, so φ ≈ 1.30 means the plan is not right on the line; it has about 30% room.`,
    figure: FeasibilityFigure,
  },
  {
    id: '04',
    name: 'Stochastic engine: confidence-based planning',
    scholar: 'Roy 1952 safety-first · Blanchett',
    plain:
      'Vestry can simulate your wealth path under 20,000 market and inflation scenarios to ensure your plan stands up to real-world uncertainty. Guided by professional skill, Vestry will show you the exact contribution required to buy 80% or 90% funding confidence.',
    evidenceValue: '80% / 90%',
    evidenceLabel: `${fmtK(EDUCATION_HONEST.contributionFor80)}/yr buys roughly 80% confidence. ${fmtK(
      EDUCATION_HONEST.contributionFor90
    )}/yr buys roughly 90%, meaning the bills clear in 4 of 5 or 9 of 10 simulated futures.`,
    figure: MonteCarloFanFigure,
  },
  {
    id: '05',
    name: 'Dynamic adjustment: funded-ratio guardrails',
    scholar: 'Guyton–Klinger 2006',
    plain:
      'Vestry checks whether your education fund still covers the remaining school bills. If coverage falls below the lower guardrail, it nudges the plan with a small contribution increase. If coverage rises above the upper guardrail, it can reduce investment risk. Inside the band, the plan stays the course.',
    evidenceValue: '±20%',
    evidenceLabel:
      'The plan gets a 20% safety band. Below it, contributions rise in small steps; above it, Vestry can move more money into safer assets.',
    figure: GuardrailFigure,
  },
]

function ComponentRow({ component, index }: { component: Component; index: number }) {
  const {
    id,
    name,
    scholar,
    plain,
    evidenceValue,
    evidenceLabel,
    figure: Figure,
    detail: Detail,
  } = component
  const equations = EDUCATION_EQUATIONS[id]

  return (
    <ScrollReveal delay={0.02 * index} y={28}>
      <div className="grid items-center gap-8 border-t border-zinc-200 py-10 md:grid-cols-2 md:gap-14 md:py-12">
        <div>
          <div className="flex items-baseline gap-3">
            <span className="text-[13px] font-medium tabular-nums tracking-tight text-zinc-300">
              {id}
            </span>
            <h3 className="text-[18px] font-medium leading-tight tracking-tight text-zinc-900 md:text-[20px]">
              {name}
            </h3>
          </div>
          <div className="mt-1.5 text-[11px] uppercase tracking-[0.06em] text-zinc-400">
            {scholar}
          </div>
          <div className="mt-4 space-y-1.5">
            {equations.map((tex) => (
              <KatexBlock key={tex} tex={tex} />
            ))}
          </div>
          <p className="mt-4 max-w-prose text-[13px] leading-[1.7] tracking-tight text-zinc-600">
            {plain}
          </p>
          {Detail ? <Detail /> : null}
        </div>
        <div>
          <Figure />
          <div className="mt-3 flex items-baseline gap-3">
            <span className="text-[28px] font-medium leading-none tabular-nums tracking-[-0.02em] text-zinc-950 md:text-[32px]">
              {evidenceValue}
            </span>
            <span className="text-[12px] leading-[1.4] tracking-tight text-zinc-500">
              {evidenceLabel}
            </span>
          </div>
        </div>
      </div>
    </ScrollReveal>
  )
}

// ---------------------------------------------------------------------------
// Outcome banner.
// ---------------------------------------------------------------------------

function OutcomeBanner() {
  const stats = [
    {
      value: fmtK(EDUCATION_HONEST.contributionFor80),
      label: `annual contribution for 80% confidence (or ${fmtK(EDUCATION_HONEST.contributionFor90)} for 90%)`,
    },
    {
      value: fmtM(EDUCATION_HONEST.realPresentValue),
      label: 'present value of the 2026–2045 tuition ladder',
    },
    {
      value: fmtM(EDUCATION_HONEST.peakOutflowBase),
      label: `peak single-year liquidity requirement in ${EDUCATION_HONEST.peakYear}`,
    },
  ]
  const chips = [
    `80% confidence target: ${fmtK(EDUCATION_HONEST.contributionFor80)}/yr`,
    `90% confidence target: ${fmtK(EDUCATION_HONEST.contributionFor90)}/yr`,
    `Deterministic base rate: ${fmtK(EDUCATION_HONEST.requiredLevelContribution)}/yr (56% success)`,
  ]

  return (
    <ScrollReveal>
      <div className="border-t border-zinc-900/10 pt-8">
        <p className="max-w-3xl text-[20px] font-medium leading-[1.4] tracking-tight text-zinc-900 md:text-[26px]">
          An education goal is a dated, escalating, multi-currency liability (HKD & USD) — Vestry
          will model and secure it, guided by professional skill.
        </p>
        <div className="mt-8 grid gap-6 sm:grid-cols-3">
          {stats.map((stat) => (
            <div key={stat.label}>
              <div className="text-[40px] font-medium leading-none tabular-nums tracking-[-0.02em] text-zinc-950 md:text-[52px]">
                {stat.value}
              </div>
              <div className="mt-2 text-[12px] leading-[1.5] tracking-tight text-zinc-500">
                {stat.label}
              </div>
            </div>
          ))}
        </div>
        <div className="mt-6 flex flex-wrap gap-2">
          {chips.map((chip) => (
            <span
              key={chip}
              className="rounded-full bg-zinc-100 px-3 py-1 text-[11px] tabular-nums tracking-tight text-zinc-600"
            >
              {chip}
            </span>
          ))}
        </div>
      </div>
    </ScrollReveal>
  )
}

// ---------------------------------------------------------------------------
// Sleeve tags (read alongside the glide-path component).
// ---------------------------------------------------------------------------

function SleeveStrip() {
  return (
    <ScrollReveal>
      <div className="border-t border-zinc-200 pt-10 md:pt-12">
        <h3 className="text-[18px] font-medium tracking-tight text-zinc-900 md:text-[22px]">
          Multi-currency sleeve matching
        </h3>
        <p className="mt-2 mb-6 max-w-2xl text-[13px] leading-[1.7] tracking-tight text-zinc-600">
          In professional asset management, a <strong>sleeve</strong> is a ring-fenced,
          independently managed sub-portfolio. Instead of managing your education capital as a
          single pool, Vestry will partition it into two distinct currency-matched sleeves, each
          glided against its own specific horizon to eliminate unhedged FX risk.
        </p>
        <div className="grid gap-px overflow-hidden rounded-xl bg-zinc-200 sm:grid-cols-2">
          {EDUCATION_SLEEVES.map((sleeve) => (
            <div key={sleeve.id} className="bg-white p-5">
              <div className="flex items-baseline justify-between">
                <span className="text-[13px] font-medium tracking-tight text-zinc-900">
                  Sleeve {sleeve.id} — {sleeve.name}
                </span>
                <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-medium tracking-tight text-zinc-500">
                  {sleeve.currency} · {sleeve.window}
                </span>
              </div>
              <div className="mt-2 text-[12px] leading-[1.5] tracking-tight text-zinc-600">
                {sleeve.posture}
              </div>
              <div className="mt-1.5 text-[11px] leading-[1.5] tracking-tight text-zinc-400">
                {sleeve.note}
              </div>
            </div>
          ))}
        </div>
      </div>
    </ScrollReveal>
  )
}

// ---------------------------------------------------------------------------
// Beyond the savings rate — 4-layer panel + insurance callout.
// ---------------------------------------------------------------------------

function BeyondSavingsPanel() {
  return (
    <ScrollReveal>
      <div className="border-t border-zinc-200 pt-10 md:pt-12">
        <h3 className="text-[18px] font-medium tracking-tight text-zinc-900 md:text-[22px]">
          Beyond the savings rate
        </h3>
        <p className="mt-2 max-w-2xl text-[13px] leading-[1.7] tracking-tight text-zinc-600">
          A complete plan covers four layers — Vestry will secure each layer, guided by professional
          skill, going far beyond a simple savings-rate-only model.
        </p>
        <div className="mt-7 grid gap-4 md:grid-cols-2">
          {EDUCATION_BEYOND_SAVINGS.map((layer) => (
            <div
              key={layer.layer}
              className={cn(
                'rounded-xl p-5 ring-1',
                layer.insurance
                  ? 'bg-zinc-900 text-white ring-zinc-900'
                  : 'bg-white text-zinc-600 ring-zinc-900/[0.06]'
              )}
            >
              <div
                className={cn(
                  'text-[10px] font-medium uppercase tracking-[0.08em]',
                  layer.insurance ? 'text-zinc-400' : 'text-zinc-400'
                )}
              >
                {layer.layer}
                {layer.insurance ? ' · highlight' : ''}
              </div>
              <div
                className={cn(
                  'mt-2 text-[15px] font-medium tracking-tight',
                  layer.insurance ? 'text-white' : 'text-zinc-900'
                )}
              >
                {layer.title}
              </div>
              <p
                className={cn(
                  'mt-2 text-[12px] leading-[1.6] tracking-tight',
                  layer.insurance ? 'text-zinc-300' : 'text-zinc-600'
                )}
              >
                {layer.body}
              </p>
            </div>
          ))}
        </div>
      </div>
    </ScrollReveal>
  )
}

// ---------------------------------------------------------------------------
// Academic foundations strip.
// ---------------------------------------------------------------------------

function FoundationsStrip() {
  return (
    <ScrollReveal>
      <div className="border-t border-zinc-200 pt-10 md:pt-12">
        <h3 className="text-[18px] font-medium tracking-tight text-zinc-900 md:text-[22px]">
          Academic foundations
        </h3>
        <div className="mt-6 grid gap-x-10 gap-y-5 sm:grid-cols-2 lg:grid-cols-3">
          {EDUCATION_FOUNDATIONS.map((f) => (
            <div key={f.scholar} className="border-t border-zinc-100 pt-3">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-[13px] font-medium tracking-tight text-zinc-900">
                  {f.scholar}
                </span>
                <span className="shrink-0 text-[11px] tabular-nums tracking-tight text-zinc-400">
                  {f.year}
                </span>
              </div>
              <p className="mt-1.5 text-[12px] leading-[1.55] tracking-tight text-zinc-600">
                {f.contribution}
              </p>
              <div className="mt-1.5 text-[11px] tracking-tight text-zinc-400">{f.venue}</div>
            </div>
          ))}
        </div>
      </div>
    </ScrollReveal>
  )
}

// ---------------------------------------------------------------------------
// Provenance footer.
// ---------------------------------------------------------------------------

function ProvenanceFooter() {
  return (
    <div className="mt-12 border-t border-zinc-100 pt-5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[11px] leading-[1.5] tracking-tight text-zinc-400">
        {EDUCATION_PROVENANCE.map((item, i) => (
          <span key={item} className="inline-flex items-center gap-2">
            {i > 0 ? <span className="text-zinc-300">·</span> : null}
            {item}
          </span>
        ))}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Exhibit root.
// ---------------------------------------------------------------------------

export function EducationMethodology() {
  return (
    <div className="flex flex-col gap-12 md:gap-16">
      <OutcomeBanner />
      <div>
        {COMPONENTS.map((component, i) => (
          <ComponentRow key={component.id} component={component} index={i} />
        ))}
      </div>
      <SleeveStrip />
      <BeyondSavingsPanel />
      <FoundationsStrip />
      <ProvenanceFooter />
    </div>
  )
}
