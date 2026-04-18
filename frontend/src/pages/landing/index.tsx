import './landing.css'
import { motion, useScroll, useSpring } from 'framer-motion'
import { useEffect } from 'react'
import { ArchitectureSection } from '../../components/landing/ArchitectureSection'
import { CapabilitiesSection } from '../../components/landing/CapabilitiesSection'
import { Footer } from '../../components/landing/Footer'
import { ForWhomSection } from '../../components/landing/ForWhomSection'
import { HeroSection } from '../../components/landing/HeroSection'
import { ManifestoSection } from '../../components/landing/ManifestoSection'
import { MarketGapSection } from '../../components/landing/MarketGapSection'
import { ProofSection } from '../../components/landing/ProofSection'
import { RoadmapSection } from '../../components/landing/RoadmapSection'

// New narrative arc:
//   00 hero       — name the audience, name the moat
//   01 manifesto  — the missing layer (chart vs question)
//   02 gap        — four tombstones (Mint/Cleo/Origin/ChatGPT) + 4×7 comparison table
//   03 architecture — how it actually thinks (kept; strongest visual)
//   04 proof      — six receipts: things we do, others cannot
//   05 demo       — capabilities, watch it reason
//   06 who        — four named personas + honest exclusion
//   07 roadmap    — confident phases, no fake bank-sync promises
//   08 footer     — waitlist, location-agnostic
export function LandingPage() {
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
      <motion.div
        style={{ scaleX }}
        className="fixed top-0 left-0 right-0 h-px bg-zinc-900 z-[60] origin-left"
      />

      <HeroSection />
      <ManifestoSection />
      <MarketGapSection />
      <ArchitectureSection />
      <ProofSection />
      <CapabilitiesSection />
      <ForWhomSection />
      <RoadmapSection />
      <Footer />
    </div>
  )
}

export default LandingPage
