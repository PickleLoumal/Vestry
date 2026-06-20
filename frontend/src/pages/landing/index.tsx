import './landing.css'
import { ToolPermissionCardLookupDataProvider } from '@/pages/ChatPage/ToolPermissionCard'
import { useEffect } from 'react'
import { CtaSection } from '../../components/landing/CtaSection'
import { FaqSection } from '../../components/landing/FaqSection'
import {
  BooksSection,
  BudgetSection,
  CitationSection,
  TeamSection,
  TripExampleSection,
} from '../../components/landing/FeatureSections'
import { GoalsSection } from '../../components/landing/GoalsSection'
import { HeroSection } from '../../components/landing/HeroSection'
import { LandingNav } from '../../components/landing/LandingNav'
import { LedgerSection } from '../../components/landing/LedgerSection'
import { ManifestoSection } from '../../components/landing/ManifestoSection'
import { MemoryDreamSection } from '../../components/landing/MemoryDreamSection'
import { PrinciplesSection } from '../../components/landing/PrinciplesSection'
import { DEMO_LOOKUP_DATA } from '../../components/landing/mockData'

// Apple-staged, Ramp-structured: particle-ring hero → three design principles
// → a worked trip example → bookkeeping automation → budgets → cited, verified
// answers → the agent team → memory + Dream → one dark manifesto → goals →
// the deliberately-non-AI ledger gallery → accordion FAQ → CTA.
// Functional, not technical: no architecture talk.
export function LandingPage() {
  useEffect(() => {
    window.scrollTo(0, 0)
    if ('scrollRestoration' in history) {
      history.scrollRestoration = 'manual'
    }
  }, [])

  return (
    <div className="min-h-screen select-none bg-white font-sans text-[16px] text-zinc-900 font-normal tracking-[-0.01em]">
      <LandingNav />
      <HeroSection />
      <PrinciplesSection />
      <ToolPermissionCardLookupDataProvider value={DEMO_LOOKUP_DATA}>
        <TripExampleSection />
        <BooksSection />
        <BudgetSection />
        <CitationSection />
        <TeamSection />
        <MemoryDreamSection />
        <ManifestoSection />
        <GoalsSection />
        <LedgerSection />
      </ToolPermissionCardLookupDataProvider>
      <FaqSection />
      <CtaSection />
    </div>
  )
}

export default LandingPage
