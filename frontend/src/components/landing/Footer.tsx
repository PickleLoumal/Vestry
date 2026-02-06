import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

export function Footer() {
  return (
    <footer className="bg-[#f5f4f0] border-t border-zinc-200/60">
      {/* Final CTA */}
      <div className="py-32 text-center px-6">
        <ScrollReveal>
          <h2 className="text-4xl md:text-6xl font-sans tracking-tighter text-zinc-900 mb-6">
            Ready to ask?
          </h2>
        </ScrollReveal>
        <ScrollReveal delay={0.1}>
          <p className="text-zinc-400 text-lg font-light mb-10 max-w-md mx-auto">
            Join the private beta. Your finances deserve more than a spreadsheet.
          </p>
        </ScrollReveal>
        <ScrollReveal delay={0.2}>
          <motion.button
            whileHover={{ scale: 1.03 }}
            whileTap={{ scale: 0.97 }}
            className="px-10 py-4 bg-zinc-900 text-white text-[12px] tracking-tight hover:bg-zinc-800 transition-colors duration-300"
          >
            request access
          </motion.button>
        </ScrollReveal>
      </div>

      {/* Footer bottom */}
      <div className="py-16 text-center border-t border-zinc-200/60 px-6">
        <ScrollReveal>
          <div className="text-[15px] tracking-tight text-zinc-300 mb-10">
            Vestry
          </div>
        </ScrollReveal>
        <ScrollReveal delay={0.1}>
          <div className="flex justify-center gap-10 text-[11px] tracking-tight text-zinc-400 mb-16">
            <a
              href="#"
              className="hover:text-zinc-900 transition-colors duration-300"
            >
              twitter
            </a>
            <a
              href="#"
              className="hover:text-zinc-900 transition-colors duration-300"
            >
              linkedin
            </a>
            <a
              href="#"
              className="hover:text-zinc-900 transition-colors duration-300"
            >
              github
            </a>
          </div>
        </ScrollReveal>
        <ScrollReveal delay={0.2}>
          <p className="text-[10px] text-zinc-400 tracking-tight">
            © 2026 Vestry Financial Labs. Hong Kong.
          </p>
        </ScrollReveal>
      </div>
    </footer>
  )
}
