import { motion } from 'framer-motion'
import { ScrollReveal, StaggerReveal, Counter } from './motion'

export function ParadoxSection() {
  return (
    <section id="paradox" className="py-40 md:py-56 px-6 md:px-12">
      <div className="max-w-[1400px] mx-auto">
        {/* Section number */}
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-20">
            <span className="text-[11px] text-brown-900/20 tracking-tight">
              01
            </span>
            <div className="w-12 h-px bg-brown-900/10" />
            <span className="text-[11px] text-brown-900/20 tracking-tight">
              the problem
            </span>
          </div>
        </ScrollReveal>

        {/* Header */}
        <ScrollReveal>
          <h2 className="text-5xl md:text-7xl font-sans tracking-tighter text-brown-900 mb-6">
            The HENRY Paradox
          </h2>
        </ScrollReveal>
        <ScrollReveal delay={0.1}>
          <p className="text-xl md:text-2xl text-brown-900/30 max-w-2xl leading-relaxed mb-24 font-light">
            High Earner, Not Rich Yet. Income velocity doesn't translate to
            wealth retention.
          </p>
        </ScrollReveal>

        {/* Cards */}
        <StaggerReveal
          staggerDelay={0.15}
          className="grid grid-cols-1 md:grid-cols-12 gap-6"
        >
          {/* Service Void */}
          <div className="md:col-span-8 bg-paper-light/60 border border-brown-900/5 p-10 md:p-14 rounded-sm">
            <h3 className="text-2xl font-sans text-brown-900 mb-3 tracking-tight">
              The service void
            </h3>
            <p className="text-brown-900/35 mb-16 font-light">
              Too complex for Mint. Too small for Goldman Sachs.
            </p>

            <div className="flex items-end gap-1 h-44 w-full px-4 pb-0 border-b border-brown-900/8">
              <motion.div
                initial={{ height: 0 }}
                whileInView={{ height: '36%' }}
                viewport={{ once: true }}
                transition={{
                  duration: 1.2,
                  delay: 0.3,
                  ease: [0.25, 0.1, 0.25, 1],
                }}
                className="w-1/4 bg-brown-900/5 rounded-t-sm relative flex items-center justify-center"
              >
                <span className="text-[9px] text-brown-900/25 tracking-tight">
                  retail apps
                </span>
              </motion.div>
              <div className="w-1/2 h-full border-x border-t border-dashed border-brown-900/15 bg-transparent rounded-t-sm relative flex flex-col items-center justify-center gap-2">
                <span className="text-[11px] text-brown-900 bg-paper-light px-3 py-1 rounded-full border border-brown-900/8 shadow-sm tracking-tight">
                  you are here
                </span>
                <span className="text-[9px] text-brown-900/25 tracking-tight">
                  underserved
                </span>
              </div>
              <motion.div
                initial={{ height: 0 }}
                whileInView={{ height: '80%' }}
                viewport={{ once: true }}
                transition={{
                  duration: 1.2,
                  delay: 0.5,
                  ease: [0.25, 0.1, 0.25, 1],
                }}
                className="w-1/4 bg-brown-900/80 text-paper-light rounded-t-sm relative flex items-center justify-center"
              >
                <span className="text-[9px] tracking-tight opacity-50 rotate-[-90deg]">
                  private bank
                </span>
              </motion.div>
            </div>
          </div>

          {/* Lifestyle Creep */}
          <div className="md:col-span-4 bg-brown-900 text-paper-light p-10 md:p-14 rounded-sm relative overflow-hidden">
            <h3 className="text-2xl font-sans text-paper-light mb-3 tracking-tight">
              Lifestyle creep
            </h3>
            <p className="text-white/25 mb-12 font-light">
              The silent wealth killer.
            </p>

            <div className="flex flex-col items-center justify-center">
              <div className="text-7xl md:text-8xl font-sans text-paper-light tracking-tighter font-light tabular-nums mb-2">
                <Counter value={45} suffix="%" />
              </div>
              <div className="text-[11px] tracking-tight text-white/20 mb-10">
                income leakage
              </div>
              <div className="w-full h-1 bg-white/8 rounded-full overflow-hidden">
                <motion.div
                  initial={{ width: 0 }}
                  whileInView={{ width: '45%' }}
                  viewport={{ once: true }}
                  transition={{
                    duration: 1.5,
                    delay: 0.4,
                    ease: [0.25, 0.1, 0.25, 1],
                  }}
                  className="h-full bg-brown-600"
                />
              </div>
            </div>
          </div>
        </StaggerReveal>
      </div>
    </section>
  )
}
