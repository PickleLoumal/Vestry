import './landing.css'
import { useEffect } from 'react'
import { CtaSection } from '../../components/landing/CtaSection'
import { FaqSection } from '../../components/landing/FaqSection'
import { FeatureSections } from '../../components/landing/FeatureSections'
import { HeroSection } from '../../components/landing/HeroSection'
import { LandingNav } from '../../components/landing/LandingNav'
import { LedgerSection } from '../../components/landing/LedgerSection'
import { ManifestoSection } from '../../components/landing/ManifestoSection'
import { MemoryDreamSection } from '../../components/landing/MemoryDreamSection'
import { PrinciplesSection } from '../../components/landing/PrinciplesSection'

// Apple-tone, Ramp-structured: particle-ring hero → cited answer proof →
// three design principles → three themed AI grids from the real product
// surfaces (books / team / plans) → the memory + Dream subsystem → one dark
// manifesto band → the deliberately-non-AI ledger → accordion FAQ → CTA.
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
      <FeatureSections />
      <MemoryDreamSection />
      <ManifestoSection />
      <LedgerSection />
      <FaqSection />
      <CtaSection />
    </div>
  )
}

export default LandingPage
