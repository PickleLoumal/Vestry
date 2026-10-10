import './landing.css'
import { ToolPermissionCardLookupDataProvider } from '@/components/tool-permission/ToolPermissionCard'
import { useEffect } from 'react'
import { useLocation } from 'react-router'
import { CtaSection } from '../../components/landing/CtaSection'
import { FaqSection } from '../../components/landing/FaqSection'
import {
  BooksSection,
  CitationSpotlightSection,
  LedgerSolutionSection,
  TripExampleSection,
} from '../../components/landing/FeatureSections'
import { GoalsSection } from '../../components/landing/GoalsSection'
import { HeroSection } from '../../components/landing/HeroSection'
import { LandingNav } from '../../components/landing/LandingNav'
import { MemoryDreamSection } from '../../components/landing/MemoryDreamSection'
import { PrinciplesSection } from '../../components/landing/PrinciplesSection'
import { DEMO_LOOKUP_DATA } from '../../components/landing/mockData'

// Apple-staged, Ramp-structured: particle-ring hero → three design principles
// → cited, verified answers → bookkeeping automation → a worked trip example
// → memory + Dream → goals → accordion FAQ → CTA.
export function LandingPage() {
  const location = useLocation()

  useEffect(() => {
    if ('scrollRestoration' in history) {
      history.scrollRestoration = 'manual'
    }

    if (!location.hash) {
      window.scrollTo(0, 0)
      return
    }

    const id = decodeURIComponent(location.hash.slice(1))
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(id)?.scrollIntoView({ block: 'start' })
    })

    return () => window.cancelAnimationFrame(frame)
  }, [location.hash])

  return (
    <div className="min-h-screen bg-background font-sans text-[16px] text-foreground font-normal tracking-[-0.01em]">
      <LandingNav />
      <HeroSection />
      <PrinciplesSection />
      <ToolPermissionCardLookupDataProvider value={DEMO_LOOKUP_DATA}>
        <CitationSpotlightSection />
        <BooksSection />
        <LedgerSolutionSection />
        <TripExampleSection />
        <MemoryDreamSection />
        <GoalsSection />
      </ToolPermissionCardLookupDataProvider>
      <FaqSection />
      <CtaSection />
    </div>
  )
}

export default LandingPage
