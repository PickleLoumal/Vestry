import { AgentChatDemo } from './AgentChatDemo'
import { FadeInScale, ScrollReveal } from './motion'

export function CapabilitiesSection() {
  return (
    <section id="intelligence" className="py-40 md:py-48 px-6 md:px-12 bg-[#f5f4f0]">
      <div className="max-w-[1600px] mx-auto">
        {/* Section label */}
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-8">
            <span className="text-[11px] text-zinc-400 tracking-tight">05</span>
            <div className="w-12 h-px bg-zinc-200/60" />
            <span className="text-[11px] text-zinc-400 tracking-tight">watch it reason</span>
          </div>
        </ScrollReveal>

        <ScrollReveal delay={0.1} className="mb-20 max-w-2xl">
          <h2 className="text-4xl md:text-6xl font-sans tracking-tighter text-zinc-900 mb-5">
            See the audit.
          </h2>
          <p className="text-zinc-500 text-[16px] md:text-[17px] font-light leading-[1.7] tracking-tight">
            Pick a scenario from a real high-stakes decision. Watch the generator write, then watch
            the verifier challenge it — in your browser, no signup.
          </p>
        </ScrollReveal>

        <FadeInScale>
          <div className="rounded-xl overflow-hidden border border-zinc-200/60 shadow-2xl shadow-zinc-900/5">
            <AgentChatDemo />
          </div>
        </FadeInScale>
      </div>
    </section>
  )
}
