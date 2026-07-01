import { LandingNav } from '@/components/landing/LandingNav'
import { Link } from 'react-router-dom'

const ARTICLES = [
  {
    href: '/research#education-funding-methodology',
    title: 'Education funding methodology',
    date: 'June 2026',
    description:
      'A liability-driven, glide-path, and Monte Carlo methodology for multi-horizon household education goals.',
  },
]

export function ArticlesPage() {
  return (
    <main className="min-h-screen bg-white font-sans text-[16px] font-normal text-zinc-950">
      <LandingNav theme="light" />

      <section className="research-article px-6 pb-24 pt-28 md:px-12 md:pt-36">
        <div className="mx-auto max-w-[920px]">
          <header className="text-center">
            <h1 className="font-serif text-[58px] font-normal leading-none text-zinc-950 md:text-[86px]">
              Articles
            </h1>
            <p className="mx-auto mt-6 max-w-[560px] font-serif text-[19px] leading-[1.65] text-zinc-600">
              Research notes and methodology papers from Vestry.
            </p>
          </header>

          <div className="mt-20 border-t border-zinc-200">
            {ARTICLES.map((article) => (
              <Link
                key={article.href}
                to={article.href}
                className="group grid items-start gap-4 border-b border-zinc-200 px-5 py-8 transition-colors hover:bg-zinc-50/70 md:grid-cols-[140px_1fr] md:px-8"
              >
                <div className="pt-1 font-sans text-[13px] leading-none text-zinc-500 md:pt-2">
                  {article.date}
                </div>
                <div>
                  <h2 className="font-serif text-[30px] font-normal leading-tight text-zinc-950 md:text-[38px]">
                    {article.title}
                  </h2>
                  <p className="mt-3 max-w-[640px] font-serif text-[17px] leading-[1.65] text-zinc-600">
                    {article.description}
                  </p>
                  <div className="mt-5 font-sans text-[14px] text-zinc-500 transition-colors group-hover:text-zinc-950">
                    Read article
                  </div>
                </div>
              </Link>
            ))}
          </div>
        </div>
      </section>
    </main>
  )
}

export default ArticlesPage
