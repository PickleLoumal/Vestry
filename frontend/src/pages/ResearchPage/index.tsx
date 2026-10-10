import educationReadingImageUrl from '@/assets/research/education-reading.png'
import { EducationMethodology } from '@/components/landing/EducationMethodology'
import { LandingNav } from '@/components/landing/LandingNav'
import { cn } from '@/lib/utils'
import { useLayoutEffect, useState } from 'react'
import { useLocation } from 'react-router'

type ResearchLanguage = 'en' | 'cn'

const TITLES: Record<ResearchLanguage, string> = {
  en: 'Modeling Multi-Horizon Household Education Obligations: A Multi-Period Liability-Driven Investment and Stochastic Planning Framework',
  cn: '多期家庭教育负债建模：资产负债驱动投资、滑行配置与随机规划框架',
}

const ARTICLE_META: Record<
  ResearchLanguage,
  {
    readingLabel: string
    readingTime: string
    publishedLabel: string
    published: string
    authorsLabel: string
    authors: string
    intro: string[]
  }
> = {
  en: {
    readingLabel: 'Reading time',
    readingTime: '12 Min',
    publishedLabel: 'Published',
    published: 'June 2026',
    authorsLabel: 'Authors',
    authors: 'Vestry Research',
    intro: [
      'Household education funding is conventionally modeled using single-period discounted cash flow calculations, where aggregate future obligations are collapsed into a single horizon and discounted at a constant expected portfolio return. This study demonstrates that such static approaches introduce systemic truncation biases and internal valuation inconsistencies when applied to multi-horizon, multi-currency obligations.',
      'We develop a comprehensive multi-period liability-driven investment framework that models education obligations as a dated, escalating liability ladder. In an empirical application of a multinational household with dual-currency obligations over a twenty year horizon, conventional single-horizon models mis-date cash flows, mischaracterize refundable deposits, and severely underestimate required annual contributions. Glide-path-conditioned Monte Carlo simulations further show that deterministically calculated contributions retain high shortfall risks due to intertemporal path-dependency and sequence-of-returns risk.',
    ],
  },
  cn: {
    readingLabel: '阅读时间',
    readingTime: '12 分钟',
    publishedLabel: '发表时间',
    published: '2026 年 6 月',
    authorsLabel: '作者',
    authors: 'Vestry Research',
    intro: [
      '传统上，家庭教育资金规划通常采用单期折现现金流模型，将未来多期的教育开支压缩至单一时间节点，并以固定的投资组合预期收益率进行折现。本研究表明，在面对跨期、多币种的教育开支时，这种静态估值方法会产生系统性的视界截断偏差和内部估值不一致。',
      '本文构建了一个完整的多期资产负债驱动投资框架，将教育开支视为一个具有特定时间序列、逐年递增的债务天梯。通过对一个面临双币种债务、时间跨度达二十年的跨国移居家庭进行实证模拟，本研究证实传统单期模型会错配现金流时间、误判可退还学校债券的经济属性，并严重低估所需的年度储蓄额度。',
    ],
  },
}

function LanguageSelector({
  language,
  onChange,
}: {
  language: ResearchLanguage
  onChange: (language: ResearchLanguage) => void
}) {
  const options: Array<{ label: string; value: ResearchLanguage }> = [
    { label: 'EN', value: 'en' },
    { label: 'CN', value: 'cn' },
  ]

  return (
    <fieldset className="inline-flex items-center border border-border font-sans text-[12px] leading-none text-muted-foreground">
      <legend className="sr-only">Language selector</legend>
      {options.map((option) => {
        const selected = language === option.value
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={selected}
            onClick={() => onChange(option.value)}
            className={cn(
              'px-3 py-2 font-medium transition-colors',
              selected
                ? 'bg-inverse text-inverse-foreground'
                : 'text-muted-foreground hover:bg-muted hover:text-foreground'
            )}
          >
            {option.label}
          </button>
        )
      })}
    </fieldset>
  )
}

export function ResearchPage() {
  const location = useLocation()
  const [language, setLanguage] = useState<ResearchLanguage>('en')
  const meta = ARTICLE_META[language]

  useLayoutEffect(() => {
    if (location.hash) {
      return
    }

    window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
  }, [location.hash])

  return (
    <main className="min-h-screen bg-background font-sans text-[16px] font-normal text-foreground">
      <LandingNav theme="light" />

      <article
        id="education-funding-methodology"
        className="research-article px-6 pb-20 pt-28 md:px-12 md:pb-28 md:pt-34"
      >
        <div className="mx-auto max-w-[1160px]">
          <div className="mb-3 flex justify-end">
            <LanguageSelector language={language} onChange={setLanguage} />
          </div>
          <div className="border-t border-border pt-10 md:pt-14">
            <header>
              <h1 className="max-w-[1040px] font-serif text-[44px] font-normal leading-[0.98] text-foreground md:text-[64px] lg:text-[76px]">
                {TITLES[language]}
              </h1>
            </header>

            <div className="mt-12 grid md:grid-cols-[230px_1fr] md:gap-14 lg:grid-cols-[260px_1fr] lg:gap-18">
              <aside className="mb-10 flex flex-col border-b border-border pb-8 md:mb-0 md:border-b-0 md:pb-0">
                <div className="font-sans">
                  <div className="text-[13px] font-semibold leading-none text-foreground">
                    {meta.readingLabel}
                  </div>
                  <div className="mt-3 text-[14px] leading-snug text-muted-foreground">
                    {meta.readingTime}
                  </div>
                </div>
                <dl className="mt-12 space-y-9 font-sans md:mt-auto">
                  <div>
                    <dt className="text-[13px] font-semibold leading-none text-foreground">
                      {meta.publishedLabel}
                    </dt>
                    <dd className="mt-3 text-[14px] leading-snug text-muted-foreground">
                      {meta.published}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[13px] font-semibold leading-none text-foreground">
                      {meta.authorsLabel}
                    </dt>
                    <dd className="mt-3 text-[14px] leading-snug text-muted-foreground">{meta.authors}</dd>
                  </div>
                </dl>
              </aside>

              <div className="min-w-0">
                <section>
                  {meta.intro.map((paragraph, index) => (
                    <p
                      key={paragraph}
                      className={cn(
                        index === 0 ? 'research-dropcap' : 'mt-7',
                        'font-serif text-[18px] leading-[1.78] text-strong md:text-[19px]'
                      )}
                    >
                      {paragraph}
                    </p>
                  ))}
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
              <EducationMethodology language={language} />
            </div>
          </div>
        </div>
      </article>
    </main>
  )
}

export default ResearchPage
