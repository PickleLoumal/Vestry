import { motion } from 'framer-motion'
import { ScrollReveal, Counter } from './motion'
import heroGlass from '@/assets/Gemini_Generated_Image_c2qcq1c2qcq1c2qc.png'

const metrics = [
  { value: 5, decimals: 0, unit: 'agents', label: 'coordinated pipeline' },
  { value: 100, decimals: 0, unit: '+', label: 'financial domains' },
  { value: 0, decimals: 0, unit: '', label: 'hallucination tolerance' },
]

export function HeroSection() {
  return (
    <section className="relative min-h-screen flex flex-col justify-between bg-[#f5f4f0] overflow-hidden">

      {/* ── Reference image as hero backdrop ── */}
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

      {/* Subtle vignette overlay so foreground text stays readable */}
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background: 'linear-gradient(180deg, rgba(245,244,240,0.15) 0%, rgba(245,244,240,0.6) 50%, rgba(245,244,240,1) 85%)',
        }}
      />

      {/* ── Foreground content ── */}
      <div className="relative z-10 flex-1 flex flex-col justify-between px-6 md:px-12 pt-32 pb-12">

        {/* Top-left: metadata */}
        <div className="max-w-[1400px] mx-auto w-full">
          <ScrollReveal delay={0.5}>
            <div className="space-y-1 text-[11px] md:text-[13px] tracking-tight text-zinc-500 leading-relaxed">
              <p>AI-Native Wealth Intelligence</p>
              <p>Multi-Agent Financial Reasoning</p>
            </div>
          </ScrollReveal>
        </div>

        {/* Center: slogan */}
        <div className="max-w-[1400px] mx-auto w-full flex flex-col items-start justify-center flex-1 py-16">
          <ScrollReveal delay={0.7}>
            <p className="text-xl md:text-2xl lg:text-[28px] text-zinc-700 font-light leading-[1.35] max-w-xl tracking-[-0.01em]">
              Ask your money anything.<br />
              <span className="text-zinc-400">
                Real answers. Real numbers.
              </span>
            </p>
          </ScrollReveal>

          <ScrollReveal delay={1.1} className="mt-10">
            <motion.button
              whileHover={{ scale: 1.03 }}
              whileTap={{ scale: 0.97 }}
              className="px-10 py-4 bg-zinc-950 text-white text-[14px] tracking-tight hover:bg-zinc-800 transition-colors duration-300"
            >
              Request Access
            </motion.button>
          </ScrollReveal>
        </div>

        {/* Bottom: metrics + scroll indicator */}
        <div className="max-w-[1400px] mx-auto w-full flex flex-col lg:flex-row items-end justify-between gap-8">

          {/* Metrics */}
          <ScrollReveal delay={1.2}>
            <div className="flex gap-12 md:gap-16">
              {metrics.map((m) => (
                <div key={m.label} className="min-w-[80px]">
                  <div className="flex items-baseline gap-1.5 mb-1">
                    <span className="text-xl md:text-2xl text-zinc-700 tabular-nums tracking-tight font-light">
                      <Counter value={m.value} decimals={m.decimals} />
                    </span>
                    {m.unit && (
                      <span className="text-xs text-zinc-400">{m.unit}</span>
                    )}
                  </div>
                  <div className="text-[10px] text-zinc-400 tracking-tight">
                    {m.label}
                  </div>
                </div>
              ))}
            </div>
          </ScrollReveal>

          {/* Scroll indicator */}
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
