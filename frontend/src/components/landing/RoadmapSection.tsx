import { Badge } from '../common'

export function RoadmapSection() {
  return (
    <section id="roadmap" className="py-32 px-6 bg-brown-900 text-paper-light relative overflow-hidden">
      <div className="absolute inset-0 opacity-5 bg-noise"></div>
      <div className="max-w-[1400px] mx-auto grid md:grid-cols-2 gap-16 relative z-10">
        <div>
          <Badge dark>The Masterplan</Badge>
          <h2 className="text-5xl font-serif mt-8 mb-6">From Tool to System.</h2>
          <p className="text-white/50 text-lg max-w-md leading-relaxed">
            We are building this slowly, deliberately, and securely. No shortcuts.
          </p>
        </div>
        
        <div className="space-y-16 border-l border-white/10 pl-12 py-4">
          <div className="relative">
            <span className="absolute -left-[55px] top-1 w-3 h-3 bg-white rounded-full ring-4 ring-brown-900"></span>
            <div className="text-[10px] font-mono uppercase tracking-widest text-white/40 mb-2">Phase 01 / Now</div>
            <h3 className="text-2xl font-serif mb-3">Smart Ledger</h3>
            <p className="text-white/60 max-w-sm">MVP Release. Local-first data ingestion, bank syncing, and manual entry refinement.</p>
          </div>
          <div className="relative opacity-60">
            <span className="absolute -left-[55px] top-1 w-3 h-3 bg-transparent border border-white rounded-full ring-4 ring-brown-900"></span>
            <div className="text-[10px] font-mono uppercase tracking-widest text-white/40 mb-2">Phase 02 / Q3 2025</div>
            <h3 className="text-2xl font-serif mb-3">The Brain</h3>
            <p className="text-white/60 max-w-sm">Integration of Scout & Guardian. Automated news filtering and basic hallucination checks.</p>
          </div>
          <div className="relative opacity-30">
            <span className="absolute -left-[55px] top-1 w-3 h-3 bg-transparent border border-white rounded-full ring-4 ring-brown-900"></span>
            <div className="text-[10px] font-mono uppercase tracking-widest text-white/40 mb-2">Phase 03 / 2026</div>
            <h3 className="text-2xl font-serif mb-3">Full Sovereignty</h3>
            <p className="text-white/60 max-w-sm">Private cloud deployment. Multi-entity structures. Human CPA interface.</p>
          </div>
        </div>
      </div>
    </section>
  )
}

