import { VestryLogo } from '@/components/brand/VestryLogo'
import { EducationMethodology } from '@/components/landing/EducationMethodology'
import { Link } from 'react-router-dom'

const ARTICLE_META = [
  { label: 'Type', value: 'Working paper · v3' },
  { label: 'Authors', value: 'Vestry Research' },
  { label: 'Published', value: 'June 2026' },
  {
    label: 'Keywords',
    value:
      'Liability-driven investing · glide path · Monte Carlo · funded ratio · goals-based wealth management',
  },
]

export function ResearchPage() {
  return (
    <main className="min-h-screen bg-white text-zinc-950">
      <header className="sticky top-0 z-40 border-b border-zinc-200/70 bg-white/85 px-6 backdrop-blur-xl md:px-12">
        <div className="mx-auto flex h-[62px] max-w-[860px] items-center justify-between">
          <Link
            to="/"
            className="inline-flex items-center gap-4 text-[15px] font-medium tracking-[-0.02em] text-zinc-950"
            aria-label="Vestry home"
          >
            <VestryLogo className="size-8" />
            <span>Vestry</span>
          </Link>
          <Link
            to="/"
            className="rounded-md px-3 py-2 text-[13px] tracking-tight text-zinc-500 transition-colors hover:text-zinc-950 focus:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15"
          >
            Back to landing
          </Link>
        </div>
      </header>

      <article id="education-funding-methodology" className="px-6 py-14 md:px-12 md:py-20">
        <div className="mx-auto max-w-[760px]">
          {/* Masthead */}
          <div className="border-b border-zinc-200 pb-10">
            <div className="font-serif text-[12px] font-medium uppercase tracking-[0.14em] text-zinc-400">
              Vestry Research · Working paper
            </div>
            <h1 className="mt-5 font-serif text-[30px] font-semibold leading-[1.18] tracking-[-0.02em] text-zinc-950 md:text-[40px]">
              Modeling a Multi-Horizon Household Education-Funding Goal: A Liability-Driven,
              Glide-Path, and Monte-Carlo Methodology
            </h1>
            <div className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-1 font-serif text-[14px] text-zinc-600">
              <span className="font-medium text-zinc-800">Vestry Research</span>
              <span className="text-zinc-300">·</span>
              <span>June 2026</span>
              <span className="text-zinc-300">·</span>
              <span>Working paper, v3</span>
            </div>

            <dl className="mt-8 grid gap-4 sm:grid-cols-2">
              {ARTICLE_META.map((item) => (
                <div key={item.label} className="border-t border-zinc-100 pt-3">
                  <dt className="font-serif text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-400">
                    {item.label}
                  </dt>
                  <dd className="mt-1 font-serif text-[13.5px] leading-[1.45] text-zinc-700">
                    {item.value}
                  </dd>
                </div>
              ))}
            </dl>
          </div>

          {/* Abstract */}
          <section className="border-b border-zinc-200 py-10">
            <h2 className="font-serif text-[13px] font-semibold uppercase tracking-[0.1em] text-zinc-500">
              Abstract
            </h2>
            <p className="mt-4 font-serif text-[15.5px] leading-[1.7] tracking-[-0.003em] text-zinc-700">
              Household education funding is routinely modeled with a single-bullet
              discounted-cash-flow (DCF) calculation: a future sticker price is discounted at a
              constant expected return, and a funded ratio is reported against current assets. We
              show this is internally inconsistent and systematically biased for a realistic
              multi-horizon, multi-currency goal. Using a Hong Kong family funding two children
              through Hong Kong International School (HKIS) K-12 in HKD and a US university pool in
              USD across a full 2026–2045 horizon, we show that collapsing this dated liability
              stream into one 2038 bullet truncates the horizon, mis-dates every remaining flow,
              mixes future- and present-value units, sets the nominal target too low, and books a
              refundable school debenture as a consumed cost. The naive method reports a comfortable
              &ldquo;94% funded&rdquo; position; re-valuing the real liabilities as a dated,
              escalating ladder lowers the funded ratio to ≈84% (US-average) or ≈72% (elite) at a
              4.5% discount, and to 54–74% once the debenture and conservative discounting are
              considered. A live glide-path-conditioned Monte Carlo (20,000 seeded paths) shows that
              even the deterministically &ldquo;fully funded&rdquo; HK$184k/yr contribution clears
              every tuition payment in only ≈56% of paths; reaching 80% / 90% success requires
              ≈HK$410k / HK$571k per year. A peak single-year liquidity stress of ≈HK$2.3–3.3M in
              2042 is invisible to a bullet model yet is the family&rsquo;s most decision-critical
              fact. We propose an integrated methodology — a liability cash-flow ladder, a
              two-sleeve glide path, a required-versus-affordable feasibility layer, a
              glide-path-conditioned Monte Carlo, and funded-ratio guardrails — and argue that
              funding adequacy should be communicated as a distribution governed by scenarios,
              sensitivities, and guardrails, not a point estimate.
            </p>
          </section>

          <EducationMethodology />
        </div>
      </article>
    </main>
  )
}

export default ResearchPage
