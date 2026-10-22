import { Button } from '@/components/ui/Button'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { ChevronLeft, ChevronRight } from '@/components/icons/AppIcons'
import { useState } from 'react'
import investorGovIcon from './assets/research/investor-gov.png'
import oxfordAcademicIcon from './assets/research/oxford-academic.png'
import './onboarding-insights.css'
import allocationIllustration from './assets/research/allocation.png'
import planningIllustration from './assets/research/planning.png'
import preservationIllustration from './assets/research/preservation.png'
import wileyIcon from './assets/research/wiley.png'

const INSIGHTS = [
  {
    title: 'Master your personal finances to build lasting wealth.',
    illustration: planningIllustration,
    scope:
      'Reflects research association per one-standard-deviation increase in planning score, controlling for income and household characteristics. Not a guaranteed or predicted gain.',
    authors: 'Ameriks, Caplin & Leahy · 2003',
    paper: 'Wealth Accumulation and the Propensity to Plan',
    journal: 'The Quarterly Journal of Economics',
    sourceIcon: oxfordAcademicIcon,
    url: 'https://doi.org/10.1162/00335530360698487',
  },
  {
    title: 'Put your assets in balance.',
    illustration: allocationIllustration,
    value: '1,800',
    prefix: '$',
    suffix: '',
    unit: 'In annual returns at stake per $100,000 invested.',
    takeaway: 'Poor diversification can leave your money earning less for the same risk.',
    scope:
      'Illustrative conversion of a 1.8-percentage-point expected return loss for the most affected 20% of Dutch households studied, versus an efficient portfolio at the same risk.',
    authors: 'von Gaudecker · 2015',
    paper:
      'How Does Household Portfolio Diversification Vary with Financial Literacy and Financial Advice?',
    journal: 'The Journal of Finance',
    sourceIcon: wileyIcon,
    url: 'https://doi.org/10.1111/jofi.12231',
  },
  {
    title: 'Keep more for your future.',
    illustration: preservationIllustration,
    value: '29,000',
    prefix: '≈$',
    suffix: '',
    unit: 'More wealth retained over 20 years with lower fees.',
    takeaway: 'Small annual costs can take a large bite out of your family’s wealth.',
    scope:
      'SEC illustration: $100,000, 4% annual growth, 0.25% versus 1% annual fees. Approximately $208,000 versus $179,000 after 20 years. Hypothetical, not a forecast.',
    authors: 'SEC · Investor.gov',
    paper: 'Understanding Fees',
    journal: 'U.S. Securities and Exchange Commission',
    sourceIcon: investorGovIcon,
    url: 'https://www.investor.gov/introduction-investing/getting-started/understanding-fees',
  },
] as const

export function OnboardingCompletionInsights({ onEnter }: { onEnter: () => void }) {
  const [index, setIndex] = useState(0)
  const reduceMotion = useReducedMotion()
  const insight = INSIGHTS[index]
  const isLast = index === INSIGHTS.length - 1

  return (
    <section
      aria-label="Why manage your wealth"
      className="wealth-insights mx-auto w-full max-w-3xl"
    >
      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={index}
          initial={reduceMotion ? false : { opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
          transition={{ duration: reduceMotion ? 0 : 0.32, ease: [0.22, 1, 0.36, 1] }}
          className="wealth-insights-content"
          aria-live="polite"
          aria-atomic="true"
        >
          <h1 className="wealth-insights-title">{insight.title}</h1>
          <div className="wealth-insights-hero">
            <div className="wealth-insights-message">
              {'value' in insight ? (
                <>
                  <p className="wealth-insights-number">
                    <span className="wealth-insights-prefix">{insight.prefix}</span>
                    {insight.value}
                    <span className="wealth-insights-suffix">{insight.suffix}</span>
                  </p>
                  <p className="wealth-insights-unit">{insight.unit}</p>
                  <p className="onboarding-copy mt-5 max-w-[30ch] text-muted-foreground">
                    {insight.takeaway}
                  </p>
                </>
              ) : (
                <>
                  <p className="onboarding-copy mb-2 text-muted-foreground">Up to</p>
                  <p className="wealth-insights-statement">
                    <strong>
                      <span className="block">20% higher</span>
                      <span className="block">net worth</span>
                    </strong>
                  </p>
                  <p className="onboarding-copy mt-4 text-secondary-text">
                    Associated with stronger financial planning. Take control of your financial
                    future today.
                  </p>
                </>
              )}
            </div>
            <img
              src={insight.illustration}
              alt=""
              aria-hidden="true"
              width={1254}
              height={1254}
              className="wealth-insights-illustration"
              draggable={false}
            />
          </div>
          <p className="onboarding-detail wealth-insights-scope text-muted-foreground">
            {index === 0 ? <em className="italic">{insight.scope}</em> : insight.scope}
          </p>
        </motion.div>
      </AnimatePresence>
      <nav
        aria-label="Research insights"
        className="wealth-insights-navigation mt-12 grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-4 sm:grid-cols-[1fr_auto_1fr]"
      >
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Back"
          className="wealth-insights-navigation-button wealth-insights-back justify-self-start"
          disabled={index === 0}
          onClick={() => setIndex(index - 1)}
        >
          <ChevronLeft className="size-5" aria-hidden="true" />
        </Button>
        <a
          href={insight.url}
          target="_blank"
          rel="noopener noreferrer"
          title={`${insight.paper} — ${insight.journal}`}
          aria-label={`Reference: ${insight.authors}. ${insight.paper}. ${insight.journal}.`}
          className="onboarding-detail inline-flex min-w-0 max-w-full items-center justify-self-center gap-2 rounded-full bg-background py-1 pr-3 pl-[7px] text-muted-foreground no-underline shadow-[0_1px_4px_rgba(0,0,0,calc(0.06*var(--shadow-strength)))] transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-subtle focus-visible:outline-offset-4"
        >
          <img
            src={insight.sourceIcon}
            alt=""
            aria-hidden="true"
            className="size-4 shrink-0 rounded-full object-contain"
          />
          <span className="min-w-0 truncate">{insight.authors}</span>
        </a>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={isLast ? 'Enter Vestry' : 'Continue'}
          className="wealth-insights-navigation-button wealth-insights-next justify-self-end"
          onClick={() => (isLast ? onEnter() : setIndex(index + 1))}
        >
          <ChevronRight className="size-5" aria-hidden="true" />
        </Button>
      </nav>
    </section>
  )
}
