import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

// "Receipts" section. Six concrete capabilities Vestry has TODAY that no other tool offers
// in combination. Each item is phrased as an anti-feature: "while X does Y, we do Z".
// The visual treatment is editorial — a price-list / spec-sheet aesthetic.
interface Receipt {
  num: string
  title: string
  vs: string
  detail: string
  technical: string
}

const receipts: Receipt[] = [
  {
    num: '01',
    title: 'Every number cites its source.',
    vs: 'ChatGPT hallucinates. Vestry refuses to.',
    detail:
      'Behind every figure is a clickable trail to the exact transaction, statement line, or web source. Click any claim, see the receipt.',
    technical: 'Citation system · typed fact ledger',
  },
  {
    num: '02',
    title: 'Two agents in series.',
    vs: 'Other tools ship the first draft. We ship the audit.',
    detail:
      'A generator writes the answer. A separate verifier walks every cited claim, recomputes derived ones, and removes anything it cannot trust.',
    technical: 'LangGraph · synthesis → verification node',
  },
  {
    num: '03',
    title: 'Manual entry, by design.',
    vs: 'Bank-API coverage is a fiction outside a few markets.',
    detail:
      'Type a transaction in seconds. Bulk-import any CSV. Forward bank emails. The friction is the audit trail you actually want.',
    technical: 'Multi-source ingest · CSV / email parsing',
  },
  {
    num: '04',
    title: 'Nothing to sell you.',
    vs: 'Cleo pushes cash advances. Origin routes you into its own products. We do neither.',
    detail:
      'No commission, no advance, no fee skim, no preferred broker. The only thing Vestry monetizes is the subscription — which means the only thing the agent ever optimizes for is your answer.',
    technical: 'No product upsell · subscription-only business model',
  },
  {
    num: '05',
    title: 'Stress-test before you commit.',
    vs: 'Your banker replies next week. Vestry simulates in seconds.',
    detail:
      'Run "what if I commit to this in Q3" against live cash flow, equity vesting, market volatility, and credit obligations — on demand. Compare scenarios side by side.',
    technical: 'Monte Carlo simulator · scenario fork tool',
  },
  {
    num: '06',
    title: 'Skills you can teach it.',
    vs: 'YNAB has rules. Vestry has reasoning rules you write yourself.',
    detail:
      'Define when the agent should think a certain way ("I am a contractor — treat invoices over X as gross"). Skills load conditionally per route, per ledger.',
    technical: 'Skill system · conditional activation · per-user preferences',
  },
]

export function ProofSection() {
  return (
    <section id="proof" className="py-32 md:py-44 px-6 md:px-12 bg-[#f5f4f0]">
      <div className="max-w-[1400px] mx-auto">
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-10">
            <span className="text-[11px] text-zinc-400 tracking-tight">04</span>
            <div className="w-12 h-px bg-zinc-300/60" />
            <span className="text-[11px] text-zinc-400 tracking-tight">six receipts</span>
          </div>
        </ScrollReveal>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-12 lg:gap-16 mb-20">
          <div className="lg:col-span-6">
            <ScrollReveal>
              <h2 className="text-4xl md:text-6xl lg:text-[4.5rem] font-sans tracking-tighter text-zinc-900 leading-[1.0]">
                What we can give you.
                <br />
                <span className="text-zinc-400">What others cannot.</span>
              </h2>
            </ScrollReveal>
          </div>
          <div className="lg:col-span-5 lg:col-start-8 flex items-end">
            <ScrollReveal delay={0.1}>
              <p className="text-[15px] md:text-[16px] text-zinc-600 font-light leading-[1.7] tracking-tight">
                Six things Vestry does today, on a free alpha account, that no combination of Mint
                + ChatGPT + your spreadsheet can match. Not roadmap. Not coming-soon. Open the app
                and try it.
              </p>
            </ScrollReveal>
          </div>
        </div>

        {/* Editorial spec-sheet — two columns, hairline separators */}
        <div className="border-t border-zinc-200/80">
          {receipts.map((r, i) => (
            <ScrollReveal key={r.num} delay={i * 0.05}>
              <motion.div
                whileHover={{ backgroundColor: 'rgba(255,255,255,0.4)' }}
                transition={{ duration: 0.3 }}
                className="grid grid-cols-1 md:grid-cols-12 gap-6 md:gap-10 py-10 md:py-12 border-b border-zinc-200/80 group"
              >
                <div className="md:col-span-1">
                  <span className="text-[11px] text-zinc-400 tracking-tight tabular-nums">
                    {r.num}
                  </span>
                </div>
                <div className="md:col-span-5">
                  <h3 className="text-xl md:text-[26px] font-sans tracking-tight text-zinc-900 leading-[1.2] mb-3">
                    {r.title}
                  </h3>
                  <p className="text-[13px] text-zinc-500 italic font-light leading-relaxed tracking-tight">
                    {r.vs}
                  </p>
                </div>
                <div className="md:col-span-5">
                  <p className="text-[14px] md:text-[15px] text-zinc-700 font-light leading-[1.7] tracking-tight mb-3">
                    {r.detail}
                  </p>
                  <p className="text-[10px] text-zinc-400 tracking-tight font-mono">
                    {r.technical}
                  </p>
                </div>
                <div className="md:col-span-1 flex md:justify-end items-start">
                  <motion.div
                    initial={{ opacity: 0.3 }}
                    whileHover={{ opacity: 1, x: 4 }}
                    className="text-zinc-300 group-hover:text-zinc-900 transition-colors"
                  >
                    →
                  </motion.div>
                </div>
              </motion.div>
            </ScrollReveal>
          ))}
        </div>
      </div>
    </section>
  )
}
