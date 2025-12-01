import './landing.css'
import {
  Navbar,
  HeroSection,
  ParadoxSection,
  SolutionSection,
  RoadmapSection,
  PricingSection,
  Footer
} from '../../components/landing'

export function LandingPage() {
  return (
    <div className="min-h-screen bg-paper bg-noise relative">
      <Navbar />
      <HeroSection />
      <ParadoxSection />
      <SolutionSection />
      <RoadmapSection />
      <PricingSection />
      <Footer />
    </div>
  )
}

export default LandingPage
