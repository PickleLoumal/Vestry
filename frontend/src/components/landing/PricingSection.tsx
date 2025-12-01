import { SectionHeader } from './SectionHeader'
import { Icon, Icons } from '../common'

export function PricingSection() {
  return (
    <section id="pricing" className="py-32 px-6">
      <div className="max-w-[1400px] mx-auto">
        <SectionHeader 
          badge="Membership"
          title="Protocol Access"
          desc="SaaS for the platform. Compute Credits for deep reasoning."
        />

        <div className="grid md:grid-cols-3 gap-6">
          {/* Tier 1 */}
          <div className="p-10 rounded-sm border border-brown-900/10 hover:border-brown-900/30 transition-colors bg-paper-light">
            <div className="text-xs font-mono uppercase tracking-widest text-brown-900/40 mb-6">Member</div>
            <div className="text-4xl font-serif text-brown-900 mb-2">$29<span className="text-sm font-sans opacity-40">/mo</span></div>
            <p className="text-sm text-brown-900/60 mb-10">For early stage tracking.</p>
            <ul className="space-y-3 text-sm text-brown-900/70 mb-10">
              <li className="flex items-center gap-3"><span className="text-brown-600 opacity-60"><Icon size={16}>{Icons.Check}</Icon></span> Smart Ledger</li>
              <li className="flex items-center gap-3"><span className="text-brown-600 opacity-60"><Icon size={16}>{Icons.Check}</Icon></span> Bank Sync</li>
            </ul>
            <button className="w-full py-4 border border-brown-900/20 text-brown-900 text-xs font-medium uppercase tracking-widest hover:bg-brown-900 hover:text-paper-light transition-colors">Join Waitlist</button>
          </div>

          {/* Tier 2 */}
          <div className="p-10 rounded-sm bg-brown-900 text-paper-light shadow-2xl relative overflow-hidden transform scale-105 z-10">
            <div className="absolute top-0 right-0 bg-brown-600 text-paper-light px-3 py-1 text-[9px] font-mono uppercase tracking-widest">Popular</div>
            <div className="text-xs font-mono uppercase tracking-widest text-white/40 mb-6">Partner</div>
            <div className="text-4xl font-serif text-white mb-2">$99<span className="text-sm font-sans opacity-40">/mo</span></div>
            <p className="text-sm text-white/60 mb-10">Full intelligence suite.</p>
            <ul className="space-y-3 text-sm text-white/80 mb-10">
              <li className="flex items-center gap-3"><span className="text-brown-400"><Icon size={16}>{Icons.Check}</Icon></span> All 4 Agents</li>
              <li className="flex items-center gap-3"><span className="text-brown-400"><Icon size={16}>{Icons.Check}</Icon></span> Weekly Memo</li>
              <li className="flex items-center gap-3"><span className="text-brown-400"><Icon size={16}>{Icons.Check}</Icon></span> Tax Engine</li>
            </ul>
            <button className="w-full py-4 bg-brown-600 text-white text-xs font-medium uppercase tracking-widest hover:bg-paper-light hover:text-brown-900 transition-colors">Request Access</button>
          </div>

          {/* Tier 3 */}
          <div className="p-10 rounded-sm border border-brown-900/5 bg-white/40 opacity-70 hover:opacity-100 transition-all">
            <div className="text-xs font-mono uppercase tracking-widest text-brown-900/40 mb-6">Sovereign</div>
            <div className="text-4xl font-serif text-brown-900 mb-2">Custom</div>
            <p className="text-sm text-brown-900/60 mb-10">Family office infrastructure.</p>
            <ul className="space-y-3 text-sm text-brown-900/60 mb-10">
              <li className="flex items-center gap-3"><span className="text-brown-900/30"><Icon size={16}>{Icons.Check}</Icon></span> Private Cloud</li>
              <li className="flex items-center gap-3"><span className="text-brown-900/30"><Icon size={16}>{Icons.Check}</Icon></span> Multi-Entity</li>
            </ul>
            <button className="w-full py-4 border border-brown-900/10 text-brown-900/40 text-xs font-medium uppercase tracking-widest cursor-not-allowed">Invite Only</button>
          </div>
        </div>
      </div>
    </section>
  )
}

