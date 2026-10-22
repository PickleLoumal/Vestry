import educationReadingImageUrl from '@/assets/research/education-reading.png'
import { LandingNav } from '@/components/landing/LandingNav'
import { ArrowRight } from '@/components/icons/AppIcons'
import { Link } from 'react-router'

const ARTICLES = [
  {
    href: '/research',
    title: 'Education funding methodology',
    date: 'June 2026',
    imageUrl: educationReadingImageUrl,
  },
]

const ARTICLE_SUMMARY = [
  {
    label: 'Problem',
    body: 'Most wealth planning tools collapse decades of tuition into a single discounted lump sum. This math ignores the reality of a multi-decade obligation, where bills arrive on fixed dates, in different currencies, and with no room for deferral.',
  },
  {
    label: 'Pain',
    body: 'Using a single terminal date mis-dates every payment and entirely omits university costs that fall after the assumed horizon. Furthermore, treating refundable school debentures as immediate consumption expenses inflates the apparent cost, ignoring that the true economic loss is restricted to the opportunity cost of locked capital.',
  },
  {
    label: 'Methodology',
    body: 'We replace the single-bullet valuation with a dated liability ladder. This structure allows us to match assets to specific sleeves, de-risk portfolios along independent glide paths, and run path-dependent Monte Carlo simulations to calculate actual probability of success.',
  },
  {
    label: 'Result',
    body: 'Under an honest multi-period valuation, a seemingly comfortable 94% funding ratio drops to 84% or lower. The required annual saving more than doubles from HK$72,000 to HK$184,000, rising to HK$327,000 once you fund the debenture capital lock-up.',
  },
  {
    label: 'What we do',
    body: 'Vestry models household goals as structured liabilities directly linked to our ledger runtime. This architecture lets families isolate true funding gaps, stress-test their savings capacity against inflation shocks, and use dynamic guardrails to adjust contribution rates when markets shift.',
  },
] as const

export function ArticlesPage() {
  return (
    <main className="min-h-screen bg-background font-sans text-[16px] font-normal text-foreground">
      <LandingNav theme="light" />

      <section className="research-article px-6 pb-24 pt-28 md:px-8 md:pt-32">
        <div className="w-full">
          <header className="flex items-center justify-between gap-6">
            <h1 className="font-sans text-[36px] font-semibold uppercase leading-none tracking-normal text-foreground md:text-[52px] lg:text-[64px]">
              Articles
            </h1>
          </header>

          <div className="mt-14 space-y-10">
            {ARTICLES.map((article) => (
              <Link
                key={article.href}
                to={article.href}
                className="group grid items-stretch gap-8 md:grid-cols-[minmax(420px,0.95fr)_minmax(520px,1.05fr)] lg:gap-12"
              >
                <div className="grid h-full gap-8 pt-1 md:grid-cols-[minmax(0,1fr)_minmax(160px,0.6fr)] md:grid-rows-[auto_auto_1fr_auto] md:gap-10">
                  <div>
                    <h2 className="max-w-[520px] font-sans text-[22px] font-semibold leading-[1.08] text-foreground md:text-[30px]">
                      {article.title}
                    </h2>
                  </div>
                  <div className="font-sans text-[16px] leading-[1.25] text-foreground md:text-[18px]">
                    <div>Research</div>
                    <div>{article.date}</div>
                  </div>
                  <div className="border-y border-border md:col-span-2">
                    {ARTICLE_SUMMARY.map((item) => (
                      <div
                        key={item.label}
                        className="grid items-center gap-2 border-b border-border py-3 last:border-b-0 md:grid-cols-[130px_1fr]"
                      >
                        <div className="font-sans text-[11px] font-semibold uppercase leading-none tracking-normal text-foreground">
                          {item.label}
                        </div>
                        <p className="font-serif text-[13px] leading-[1.45] text-secondary-text">
                          {item.body}
                        </p>
                      </div>
                    ))}
                  </div>
                  <span className="inline-flex w-max items-center gap-2 border-b border-foreground pb-0.5 font-sans text-[14px] leading-none text-foreground md:col-span-2 md:row-start-4">
                    Read more
                    <ArrowRight
                      className="size-3.5 transition-transform group-hover:translate-x-1"
                      strokeWidth={1.75}
                      aria-hidden
                    />
                  </span>
                </div>
                <img src={article.imageUrl} alt="" className="aspect-[4/3] w-full object-cover" />
              </Link>
            ))}
          </div>
        </div>
      </section>
    </main>
  )
}

export default ArticlesPage
