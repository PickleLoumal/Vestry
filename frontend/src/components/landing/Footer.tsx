import { motion } from 'framer-motion'
import { useState } from 'react'
import { ScrollReveal } from './motion'

// Confident, location-agnostic footer. The waitlist is the entire point of this page.
export function Footer() {
  const [email, setEmail] = useState('')
  const [submitted, setSubmitted] = useState(false)

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!email || !email.includes('@')) return
    // TODO: wire to /api/waitlist endpoint when backend is ready.
    // biome-ignore lint/suspicious/noConsole: temporary stub until the waitlist endpoint ships
    console.log('[waitlist]', email)
    setSubmitted(true)
  }

  return (
    <footer id="waitlist" className="bg-[#f5f4f0] border-t border-zinc-200/60">
      <div className="py-32 md:py-44 px-6 md:px-12">
        <div className="max-w-[1100px] mx-auto">
          <ScrollReveal>
            <div className="flex items-center gap-4 mb-12">
              <span className="text-[11px] text-zinc-400 tracking-tight">08</span>
              <div className="w-12 h-px bg-zinc-300/60" />
              <span className="text-[11px] text-zinc-400 tracking-tight">join the alpha</span>
            </div>
          </ScrollReveal>

          <div className="grid grid-cols-1 md:grid-cols-12 gap-12 md:gap-16">
            <div className="md:col-span-7">
              <ScrollReveal>
                <h2 className="text-4xl md:text-6xl lg:text-[5rem] font-sans tracking-tighter text-zinc-900 leading-[1.0] mb-8">
                  If you ask "should I"
                  <br />
                  <span className="text-zinc-400">more than "what happened",</span>
                  <br />
                  we want to talk.
                </h2>
              </ScrollReveal>
              <ScrollReveal delay={0.1}>
                <p className="text-[15px] md:text-[17px] text-zinc-600 font-light leading-[1.7] tracking-tight max-w-[52ch]">
                  Private alpha. Small invite cohort. We are looking for people willing to bring
                  real numbers and real questions. In return: free for life, direct line to the
                  team, your edge cases shape the roadmap.
                </p>
              </ScrollReveal>
            </div>

            <div className="md:col-span-5 flex items-end">
              <ScrollReveal delay={0.2} className="w-full">
                {!submitted ? (
                  <form onSubmit={handleSubmit} className="w-full">
                    <label
                      htmlFor="waitlist-email"
                      className="block text-[10px] text-zinc-400 tracking-tight uppercase mb-3"
                    >
                      your email
                    </label>
                    <div className="flex gap-2 border-b border-zinc-300 pb-3">
                      <input
                        id="waitlist-email"
                        type="email"
                        required
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@example.com"
                        className="flex-1 bg-transparent text-[16px] text-zinc-900 placeholder:text-zinc-300 focus:outline-none tracking-tight"
                      />
                      <motion.button
                        type="submit"
                        whileHover={{ scale: 1.02 }}
                        whileTap={{ scale: 0.97 }}
                        className="px-5 py-2 bg-zinc-950 text-white text-[12px] tracking-tight hover:bg-zinc-800 transition-colors duration-300 shrink-0"
                      >
                        Request access →
                      </motion.button>
                    </div>
                    <p className="mt-4 text-[11px] text-zinc-400 tracking-tight leading-relaxed">
                      No spam. Reply within 48 hours from a real human.
                    </p>
                  </form>
                ) : (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.6 }}
                    className="border-l-2 border-emerald-700 pl-5 py-2"
                  >
                    <p className="text-[14px] text-zinc-900 tracking-tight font-light leading-relaxed">
                      Got it. Watch your inbox.
                    </p>
                  </motion.div>
                )}
              </ScrollReveal>
            </div>
          </div>
        </div>
      </div>

      {/* Bottom bar */}
      <div className="border-t border-zinc-200/60 py-12 px-6 md:px-12">
        <div className="max-w-[1400px] mx-auto flex flex-col md:flex-row items-start md:items-end justify-between gap-8">
          <div>
            <div className="text-[18px] tracking-tight text-zinc-900 font-light">Vestry</div>
          </div>

          <div className="flex flex-col md:items-end gap-3">
            <div className="flex items-center gap-6 text-[11px] tracking-tight text-zinc-500">
              <a href="#how-it-thinks" className="hover:text-zinc-900 transition-colors duration-300">
                architecture
              </a>
              <a href="#proof" className="hover:text-zinc-900 transition-colors duration-300">
                receipts
              </a>
              <a href="#who" className="hover:text-zinc-900 transition-colors duration-300">
                for whom
              </a>
              <a href="#roadmap" className="hover:text-zinc-900 transition-colors duration-300">
                roadmap
              </a>
              <a
                href="https://twitter.com"
                className="hover:text-zinc-900 transition-colors duration-300"
              >
                twitter
              </a>
              <a
                href="https://github.com"
                className="hover:text-zinc-900 transition-colors duration-300"
              >
                github
              </a>
            </div>
            <p className="text-[10px] text-zinc-400 tracking-tight">
              © 2026 Vestry Financial Labs Ltd. All rights reserved.
            </p>
          </div>
        </div>
      </div>
    </footer>
  )
}
