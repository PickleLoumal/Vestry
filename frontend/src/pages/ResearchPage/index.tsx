import educationReadingImageUrl from '@/assets/research/education-reading.png'
import { EducationMethodology } from '@/components/landing/EducationMethodology'
import { LandingNav } from '@/components/landing/LandingNav'

export function ResearchPage() {
  return (
    <main className="min-h-screen bg-white font-sans text-[16px] font-normal text-zinc-950">
      <LandingNav theme="light" />

      <article
        id="education-funding-methodology"
        className="research-article px-6 pb-20 pt-28 md:px-12 md:pb-28 md:pt-34"
      >
        <div className="mx-auto max-w-[1160px] border-t border-zinc-200 pt-10 md:pt-14">
          <header>
            <h1 className="max-w-[1040px] font-serif text-[44px] font-normal leading-[0.98] text-zinc-950 md:text-[64px] lg:text-[76px]">
              Modeling a Multi-Horizon Household Education-Funding Goal: A Liability-Driven,
              Glide-Path, and Monte-Carlo Methodology
            </h1>
          </header>

          <div className="mt-12 grid md:grid-cols-[230px_1fr] md:gap-14 lg:grid-cols-[260px_1fr] lg:gap-18">
            <aside className="mb-10 flex flex-col border-b border-zinc-200 pb-8 md:mb-0 md:border-b-0 md:pb-0">
              <div className="font-sans">
                <div className="text-[13px] font-semibold leading-none text-zinc-900">
                  Reading time
                </div>
                <div className="mt-3 text-[14px] leading-snug text-zinc-500">5 Min</div>
              </div>
              <dl className="mt-12 space-y-9 font-sans md:mt-auto">
                <div>
                  <dt className="text-[13px] font-semibold leading-none text-zinc-900">
                    Published
                  </dt>
                  <dd className="mt-3 text-[14px] leading-snug text-zinc-500">June 2026</dd>
                </div>
                <div>
                  <dt className="text-[13px] font-semibold leading-none text-zinc-900">Authors</dt>
                  <dd className="mt-3 text-[14px] leading-snug text-zinc-500">Vestry Research</dd>
                </div>
              </dl>
            </aside>

            <div className="min-w-0">
              <section>
                <p className="research-dropcap font-serif text-[18px] leading-[1.78] text-zinc-700 md:text-[19px]">
                  Household education funding is routinely modeled with a single-bullet
                  discounted-cash-flow (DCF) calculation: a future sticker price is discounted at a
                  constant expected return, and a funded ratio is reported against current assets.
                  We show this is internally inconsistent and systematically biased for a realistic
                  multi-horizon, multi-currency goal. Using a Hong Kong family funding two children
                  through Hong Kong International School (HKIS) K-12 in HKD and a US university pool
                  in USD across a full 2026–2045 horizon, we show that collapsing this dated
                  liability stream into one 2038 bullet truncates the horizon, mis-dates every
                  remaining flow, mixes future- and present-value units, sets the nominal target too
                  low, and books a refundable school debenture as a consumed cost.
                </p>
                <p className="mt-7 font-serif text-[18px] leading-[1.78] text-zinc-700 md:text-[19px]">
                  The naive method reports a comfortable &ldquo;94% funded&rdquo; position;
                  re-valuing the real liabilities as a dated, escalating ladder lowers the funded
                  ratio to ≈84% (US-average) or ≈72% (elite) at a 4.5% discount, and to 54–74% once
                  the debenture and conservative discounting are considered. A live
                  glide-path-conditioned Monte Carlo (20,000 seeded paths) shows that even the
                  deterministically &ldquo;fully funded&rdquo; HK$184k/yr contribution clears every
                  tuition payment in only ≈56% of paths; reaching 80% / 90% success requires
                  ≈HK$410k / HK$571k per year.
                </p>
              </section>
            </div>

            <figure className="mt-8 md:col-span-2">
              <img
                src={educationReadingImageUrl}
                alt="Child reading"
                className="aspect-[336/155] w-full object-cover"
              />
            </figure>
          </div>

          <div className="mx-auto mt-10 max-w-[820px]">
            <EducationMethodology />
          </div>
        </div>
      </article>
    </main>
  )
}

export default ResearchPage
