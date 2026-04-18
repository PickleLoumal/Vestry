import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

// Confident product evolution — no "honest solo dev" framing, no "we don't have X yet"
// confessions. Phases describe what is shipping and what is next, in product terms.
const phases = [
  {
    num: '01',
    label: 'shipping today',
    title: 'Reasoning, not reporting',
    desc: 'Generator + verifier loop. Multi-source ingest (manual, CSV, email). Citation system with typed fact ledger. Skill system for teachable reasoning. Live in private alpha.',
    active: true,
  },
  {
    num: '02',
    label: 'next',
    title: 'Onboarding at speed',
    desc: 'Universal CSV templates for the long tail of banks and brokers. Bulk reconciliation UI. Skill-packs for jurisdiction-specific tax treatment.',
    active: false,
  },
  {
    num: '03',
    label: 'after',
    title: 'Sync where sync exists',
    desc: 'Direct connections to brokers and exchanges that publish APIs. Bridge integrations for self-hosted aggregators. Continuous reconciliation.',
    active: false,
  },
  {
    num: '04',
    label: 'the long arc',
    title: 'Sovereign by default',
    desc: 'Self-hostable runtime. Family and entity structures. Optional human advisor handoff. Your data stays where you put it.',
    active: false,
  },
]

export function RoadmapSection() {
  return (
    <section id="roadmap" className="py-32 md:py-44 px-6 md:px-12 bg-[#f5f4f0]">
      <div className="max-w-[1400px] mx-auto">
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-16">
            <span className="text-[11px] text-zinc-400 tracking-tight">07</span>
            <div className="w-12 h-px bg-zinc-300/60" />
            <span className="text-[11px] text-zinc-400 tracking-tight">roadmap</span>
          </div>
        </ScrollReveal>

        <div className="grid md:grid-cols-2 gap-20 md:gap-28">
          <div>
            <ScrollReveal>
              <h2 className="text-4xl md:text-6xl lg:text-[4.5rem] font-sans tracking-tighter text-zinc-900 leading-[1.0] mb-6">
                Built deliberately.
                <br />
                <span className="text-zinc-400">Shipped continuously.</span>
              </h2>
            </ScrollReveal>
            <ScrollReveal delay={0.1}>
              <p className="text-[15px] md:text-[16px] text-zinc-600 max-w-md leading-[1.7] font-light tracking-tight">
                A focused product evolving toward one thing: an AI advisor that earns its
                conclusions. No theatre, no fake announcements — only what we can prove on screen.
              </p>
            </ScrollReveal>
          </div>

          <div className="space-y-16 relative">
            <motion.div
              initial={{ scaleY: 0 }}
              whileInView={{ scaleY: 1 }}
              viewport={{ once: true }}
              transition={{ duration: 1.5, ease: [0.25, 0.1, 0.25, 1] }}
              className="absolute left-0 top-0 bottom-0 w-px bg-zinc-300/40 origin-top"
            />

            {phases.map((phase, i) => (
              <ScrollReveal key={phase.num} delay={i * 0.12}>
                <div className="relative pl-12">
                  <motion.div
                    initial={{ scale: 0 }}
                    whileInView={{ scale: 1 }}
                    viewport={{ once: true }}
                    transition={{
                      delay: 0.3 + i * 0.18,
                      type: 'spring',
                      stiffness: 300,
                      damping: 20,
                    }}
                    className={`absolute -left-[5px] top-2 w-[10px] h-[10px] rounded-full border-2 ${
                      phase.active ? 'bg-zinc-900 border-zinc-900' : 'bg-[#f5f4f0] border-zinc-300'
                    }`}
                  />

                  <div className={phase.active ? '' : 'opacity-50'}>
                    <div className="text-[11px] tracking-tight text-zinc-400 mb-3 font-mono">
                      phase {phase.num} · {phase.label}
                    </div>
                    <h3 className="text-2xl font-sans text-zinc-900 mb-3 tracking-tight leading-tight">
                      {phase.title}
                    </h3>
                    <p className="text-zinc-600 text-[14px] max-w-md leading-[1.7] font-light tracking-tight">
                      {phase.desc}
                    </p>
                  </div>
                </div>
              </ScrollReveal>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
