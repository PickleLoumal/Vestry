import { SectionHeader } from './SectionHeader'
import { FeatureCard } from './FeatureCard'

export function ParadoxSection() {
  return (
    <section id="paradox" className="py-32 px-6">
      <div className="max-w-[1400px] mx-auto">
        <SectionHeader 
          badge="The Gap"
          title="The HENRY Paradox"
          desc="High Earner, Not Rich Yet. You are stuck in a structural void where income velocity does not translate to wealth retention."
        />

        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 min-h-[400px]">
          <FeatureCard 
            title="The Service Void" 
            subtitle="Too complex for Mint. Too small for Goldman Sachs."
            className="md:col-span-2 !bg-[#E6DDD3]/50"
          >
            <div className="mt-12 flex items-end gap-1 h-40 w-full px-8 pb-0 border-b border-brown-900/10">
              <div className="w-1/4 h-16 bg-brown-900/5 rounded-t-sm relative flex items-center justify-center">
                <span className="text-[9px] font-mono text-brown-900/30 rotate-[-90deg]">RETAIL APPS</span>
              </div>
              <div className="w-1/2 h-full border-x border-t border-dashed border-brown-900/30 bg-transparent rounded-t-sm relative flex flex-col items-center justify-center gap-2">
                <span className="text-xs font-mono text-brown-900 bg-paper-light px-3 py-1 rounded-full border border-brown-900/10 shadow-sm">YOU ARE HERE</span>
                <span className="text-[9px] font-mono text-brown-900/40 tracking-widest uppercase">Underserved</span>
              </div>
              <div className="w-1/4 h-32 bg-brown-900/80 text-paper-light rounded-t-sm relative flex items-center justify-center">
                <span className="text-[9px] font-mono rotate-[-90deg] tracking-widest opacity-60">PRIVATE BANK</span>
              </div>
            </div>
          </FeatureCard>

          <FeatureCard 
            title="Lifestyle Creep" 
            subtitle="The silent wealth killer."
            className="bg-brown-900 text-paper-light relative group"
          >
            <div className="absolute inset-0 bg-[url('https://www.transparenttextures.com/patterns/cubes.png')] opacity-10"></div>
            <div className="mt-8 relative h-full w-full flex flex-col items-center justify-center z-10">
              <div className="text-8xl font-serif mb-2 text-paper-light tracking-tighter font-light">45%</div>
              <div className="text-xs font-mono uppercase tracking-widest opacity-60 mb-8 text-center text-paper-light/80">Income Leakage</div>
              <div className="w-full h-1.5 bg-white/10 rounded-full overflow-hidden">
                <div className="w-[45%] h-full bg-brown-600 shadow-[0_0_10px_rgba(140,107,80,0.5)]"></div>
              </div>
            </div>
          </FeatureCard>
        </div>
      </div>
    </section>
  )
}

