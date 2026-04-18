import heroGlass from '@/assets/Gemini_Generated_Image_c2qcq1c2qcq1c2qc.png'
import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

// Hook lives on the moat — not on table-stakes. Multi-currency support is basic competence
// for any modern accounting tool, so it does not appear above the fold. The three proofs
// describe Vestry's actual differentiators: dual-agent reasoning, cited claims, no required
// bank API.
const proofs = [
  { value: '2', unit: 'agents', label: 'generate · verify' },
  { value: '100%', unit: 'cited', label: 'every claim traceable' },
  { value: '0', unit: 'banks needed', label: 'works without sync' },
]

export function HeroSection() {
  return (
    <section className="relative min-h-screen flex flex-col justify-between bg-[#f5f4f0] overflow-hidden">
      <motion.img
        src={heroGlass}
        alt=""
        aria-hidden
        draggable={false}
        initial={{ opacity: 0, scale: 1.02 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 1.6, ease: [0.25, 0.1, 0.25, 1] }}
        className="absolute inset-0 w-full h-full object-cover object-center pointer-events-none select-none"
      />
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background:
            'linear-gradient(180deg, rgba(245,244,240,0.18) 0%, rgba(245,244,240,0.62) 50%, rgba(245,244,240,1) 88%)',
        }}
      />

      <div className="relative z-10 flex-1 flex flex-col justify-between px-6 md:px-12 pt-32 pb-12">
        {/* Top-left: status */}
        <div className="max-w-[1400px] mx-auto w-full">
          <ScrollReveal delay={0.4}>
            <div className="flex items-center gap-3 text-[11px] md:text-[12px] tracking-tight text-zinc-500">
              <span className="inline-flex items-center gap-2">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-700/70" />
                Private alpha · invite only
              </span>
            </div>
          </ScrollReveal>
        </div>

        {/* Center: opinionated hero */}
        <div className="max-w-[1400px] mx-auto w-full flex flex-col items-start justify-center flex-1 py-10 md:py-16">
          <ScrollReveal delay={0.6}>
            <h1 className="text-[44px] md:text-[64px] lg:text-[84px] font-sans font-normal tracking-[-0.045em] leading-[0.98] text-zinc-900 max-w-[18ch]">
              The AI CFO
              <br />
              for decisions
              <br />
              <span className="text-zinc-400">you can audit.</span>
            </h1>
          </ScrollReveal>

          <ScrollReveal delay={0.85}>
            <p className="mt-8 text-[17px] md:text-[19px] text-zinc-600 font-light leading-[1.55] max-w-[52ch] tracking-[-0.005em]">
              For professionals tired of a budgeting app reporting the past too late and a chatbot
              hallucinating the future too confidently. Vestry runs{' '}
              <span className="text-zinc-900">two reasoning agents in series</span>: one writes the
              answer, another verifies every cited claim before you ever see a number.
            </p>
          </ScrollReveal>

          <ScrollReveal delay={1.1} className="mt-10">
            <div className="flex flex-wrap items-center gap-3">
              <motion.a
                href="#waitlist"
                whileHover={{ scale: 1.02 }}
                whileTap={{ scale: 0.98 }}
                className="px-8 py-3.5 bg-zinc-950 text-white text-[13px] tracking-tight hover:bg-zinc-800 transition-colors duration-300"
              >
                Request access →
              </motion.a>
              <a
                href="#how-it-thinks"
                className="px-6 py-3.5 text-[13px] tracking-tight text-zinc-600 hover:text-zinc-900 transition-colors duration-300 border-b border-transparent hover:border-zinc-900"
              >
                See how it thinks
              </a>
            </div>
          </ScrollReveal>

          <ScrollReveal delay={1.3} className="mt-6">
            <p className="text-[12px] text-zinc-400 tracking-tight max-w-[52ch] leading-relaxed">
              Not Monarch. Not Origin. Not Era. Not ChatGPT. A different kind of tool — for the
              people the rest of the market refuses to take seriously.
            </p>
          </ScrollReveal>
        </div>

        {/* Bottom: proofs + scroll cue */}
        <div className="max-w-[1400px] mx-auto w-full flex flex-col lg:flex-row items-end justify-between gap-8">
          <ScrollReveal delay={1.2}>
            <div className="flex gap-10 md:gap-14">
              {proofs.map((p) => (
                <div key={p.label} className="min-w-[88px]">
                  <div className="flex items-baseline gap-1.5 mb-1.5">
                    <span className="text-2xl md:text-3xl text-zinc-800 tabular-nums tracking-tight font-light">
                      {p.value}
                    </span>
                    <span className="text-[11px] text-zinc-400">{p.unit}</span>
                  </div>
                  <div className="text-[10px] text-zinc-400 tracking-tight">{p.label}</div>
                </div>
              ))}
            </div>
          </ScrollReveal>

          <motion.div
            animate={{ y: [0, 8, 0] }}
            transition={{
              repeat: Number.POSITIVE_INFINITY,
              duration: 2,
              ease: 'easeInOut',
            }}
            className="hidden md:flex flex-col items-center gap-2 text-zinc-400"
          >
            <span className="text-[10px] tracking-tight text-zinc-400">scroll</span>
            <div className="w-px h-8 bg-zinc-300" />
          </motion.div>
        </div>
      </div>
    </section>
  )
}
