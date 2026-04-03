import './landing.css'
import { motion, useScroll, useSpring } from 'framer-motion'
import { useEffect } from 'react'
import { ArchitectureSection } from '../../components/landing/ArchitectureSection'
import { CapabilitiesSection } from '../../components/landing/CapabilitiesSection'
import { Footer } from '../../components/landing/Footer'
import { HeroSection } from '../../components/landing/HeroSection'
import { ManifestoSection } from '../../components/landing/ManifestoSection'
import { RoadmapSection } from '../../components/landing/RoadmapSection'

export function LandingPage() {
  // Force scroll to top on mount — prevents browser scroll restoration
  useEffect(() => {
    window.scrollTo(0, 0)
    if ('scrollRestoration' in history) {
      history.scrollRestoration = 'manual'
    }
  }, [])

  const { scrollYProgress } = useScroll()
  const scaleX = useSpring(scrollYProgress, {
    stiffness: 100,
    damping: 30,
    restDelta: 0.001,
  })

  return (
    <div className="min-h-screen bg-[#f5f4f0] font-sans text-[16px] text-zinc-900 font-normal tracking-[-0.01em] relative">
      {/* Scroll progress — 1px line at top of viewport, above GlobalNav */}
      <motion.div
        style={{ scaleX }}
        className="fixed top-0 left-0 right-0 h-px bg-zinc-900 z-[60] origin-left"
      />

      <HeroSection />
      <ManifestoSection />
      <ArchitectureSection />
      <CapabilitiesSection />
      <RoadmapSection />
      <Footer />
    </div>
  )
}

export default LandingPage
