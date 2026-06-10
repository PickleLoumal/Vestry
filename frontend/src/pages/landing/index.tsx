import './landing.css'
import { useEffect } from 'react'
import { CtaSection } from '../../components/landing/CtaSection'
import { FaqSection } from '../../components/landing/FaqSection'
import { FeatureSections } from '../../components/landing/FeatureSections'
import { HeroSection } from '../../components/landing/HeroSection'
import { LandingNav } from '../../components/landing/LandingNav'
import { LedgerSection } from '../../components/landing/LedgerSection'
import { ManifestoSection } from '../../components/landing/ManifestoSection'
import { PrinciplesSection } from '../../components/landing/PrinciplesSection'
import { StatsSection } from '../../components/landing/StatsSection'

// Ramp Intelligence-mirrored structure: particle-ring hero (headline + email
// capture) → three design principles → three themed AI grids built from the
// real product surfaces (books / team / plans, each a Ramp-style asymmetric
// tile grid) → one dark manifesto band → the deliberately-non-AI ledger
// compressed into a single grid → dark big-number proof cards → accordion
// FAQ → CTA. Functional, not technical: no architecture talk on the page.
export function LandingPage() {
  useEffect(() => {
    window.scrollTo(0, 0)
    if ('scrollRestoration' in history) {
      history.scrollRestoration = 'manual'
    }
  }, [])

  return (
    <div className="min-h-screen bg-white font-sans text-[16px] text-zinc-900 font-normal tracking-[-0.01em]">
      <LandingNav />
      <HeroSection />
      <PrinciplesSection />
      <FeatureSections />
      <ManifestoSection />
      <LedgerSection />
      <StatsSection />
      <FaqSection />
      <CtaSection />
    </div>
  )
}

export default LandingPage
