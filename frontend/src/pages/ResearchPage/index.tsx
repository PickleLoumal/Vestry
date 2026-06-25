import { VestryLogo } from '@/components/brand/VestryLogo'
import { EducationMethodology } from '@/components/landing/EducationMethodology'
import { Link } from 'react-router-dom'

const ARTICLE_META = [
  { label: 'Article', value: '01' },
  { label: 'Method', value: 'Liability-driven education funding' },
  { label: 'Evidence', value: 'PAPER-draft-v3 · companion scripts' },
]

export function ResearchPage() {
  return (
    <main className="min-h-screen bg-white text-zinc-950">
      <header className="sticky top-0 z-40 border-b border-zinc-200/70 bg-white/85 px-6 backdrop-blur-xl md:px-12">
        <div className="mx-auto flex h-[62px] max-w-[1200px] items-center justify-between">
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

      <article id="education-funding-methodology" className="px-6 py-16 md:px-12 md:py-24">
        <div className="mx-auto max-w-[1200px]">
          <div className="border-b border-zinc-200 pb-10 md:pb-14">
            <div className="grid gap-10 md:grid-cols-[minmax(0,0.72fr)_minmax(260px,0.28fr)] md:items-end">
              <div>
                <div className="text-[12px] font-medium tracking-tight text-zinc-400">
                  Research / article 01
                </div>
                <h1 className="mt-5 max-w-4xl text-[44px] font-medium leading-[0.98] tracking-[-0.035em] text-zinc-950 md:text-[72px]">
                  Education funding as a dated liability.
                </h1>
                <p className="mt-6 max-w-2xl text-[17px] leading-[1.55] tracking-tight text-zinc-600 md:text-[20px]">
                  The research trail behind the landing-page result: the cash-flow ladder,
                  present-value target, glide-path allocation, required top-up, Monte Carlo
                  confidence targets, and model limitations.
                </p>
              </div>

              <dl className="grid gap-4">
                {ARTICLE_META.map((item) => (
                  <div key={item.label} className="border-t border-zinc-100 pt-3">
                    <dt className="text-[11px] font-medium tracking-tight text-zinc-400">
                      {item.label}
                    </dt>
                    <dd className="mt-1 text-[13px] leading-[1.35] tracking-tight text-zinc-800">
                      {item.value}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>

          <div className="pt-10 md:pt-14">
            <EducationMethodology />
          </div>
        </div>
      </article>
    </main>
  )
}

export default ResearchPage
