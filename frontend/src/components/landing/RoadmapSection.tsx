import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

const phases = [
  {
    num: '01',
    label: 'now',
    title: 'Multi-Agent Intelligence',
    desc: 'All 4 agents operational. RAG-powered orchestration. Streaming responses with live reasoning chain. Citation system v6.',
    active: true,
  },
  {
    num: '02',
    label: 'q3 2026',
    title: 'Connected Finance',
    desc: 'Automated bank sync. Real-time portfolio tracking. Tax optimization engine. Mobile companion.',
    active: false,
  },
  {
    num: '03',
    label: '2027',
    title: 'Full Sovereignty',
    desc: 'Private cloud deployment. Multi-entity structures (family, business). Human CPA handoff interface.',
    active: false,
  },
]

export function RoadmapSection() {
  return (
    <section id="roadmap" className="py-40 md:py-56 px-6 md:px-12 bg-[#f5f4f0]">
      <div className="max-w-[1400px] mx-auto">
        {/* Section label */}
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-20">
            <span className="text-[11px] text-zinc-400 tracking-tight">
              04
            </span>
            <div className="w-12 h-px bg-zinc-300/60" />
            <span className="text-[11px] text-zinc-400 tracking-tight">
              roadmap
            </span>
          </div>
        </ScrollReveal>

        <div className="grid md:grid-cols-2 gap-24 md:gap-32">
          {/* Left text */}
          <div>
            <ScrollReveal>
              <h2 className="text-5xl md:text-7xl font-sans tracking-tighter text-zinc-900 mb-6">
                From tool
                <br />
                to system.
              </h2>
            </ScrollReveal>
            <ScrollReveal delay={0.1}>
              <p className="text-zinc-500 text-lg max-w-md leading-relaxed font-light">
                We are building this slowly, deliberately, and securely. No
                shortcuts.
              </p>
            </ScrollReveal>
          </div>

          {/* Right timeline */}
          <div className="space-y-20 relative">
            {/* Timeline line */}
            <motion.div
              initial={{ scaleY: 0 }}
              whileInView={{ scaleY: 1 }}
              viewport={{ once: true }}
              transition={{ duration: 1.5, ease: [0.25, 0.1, 0.25, 1] }}
              className="absolute left-0 top-0 bottom-0 w-px bg-zinc-300/40 origin-top"
            />

            {phases.map((phase, i) => (
              <ScrollReveal key={phase.num} delay={i * 0.15}>
                <div className="relative pl-12">
                  {/* Dot */}
                  <motion.div
                    initial={{ scale: 0 }}
                    whileInView={{ scale: 1 }}
                    viewport={{ once: true }}
                    transition={{
                      delay: 0.3 + i * 0.2,
                      type: 'spring',
                      stiffness: 300,
                      damping: 20,
                    }}
                    className={`absolute -left-[5px] top-2 w-[10px] h-[10px] rounded-full border-2 ${
                      phase.active
                        ? 'bg-zinc-900 border-zinc-900'
                        : 'bg-[#f5f4f0] border-zinc-300'
                    }`}
                  />

                  <div className={phase.active ? '' : 'opacity-40'}>
                    <div className="text-[11px] tracking-tight text-zinc-400 mb-3">
                      phase {phase.num} · {phase.label}
                    </div>
                    <h3 className="text-2xl font-sans text-zinc-900 mb-3 tracking-tight">
                      {phase.title}
                    </h3>
                    <p className="text-zinc-500 max-w-sm leading-relaxed font-light">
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
