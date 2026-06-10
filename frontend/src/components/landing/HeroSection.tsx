import { AccessForm } from './AccessForm'
import { ParticleRing } from './ParticleRing'
import { ScrollReveal } from './motion'

/**
 * Ramp Intelligence-style hero: a pale tinted field, a full-bleed particle
 * ring breathing behind centered type, email capture inside the ring's void.
 */
export function HeroSection() {
  return (
    <section className="relative overflow-hidden bg-gradient-to-b from-[#e8edf6] via-[#eef1f8] to-white">
      <ParticleRing className="absolute inset-0 w-full h-full pointer-events-none" />

      <div className="relative px-6 md:px-12 pt-44 md:pt-56 pb-44 md:pb-60">
        <div className="max-w-[840px] mx-auto w-full text-center">
          <ScrollReveal>
            <div className="text-[13px] tracking-tight text-zinc-500 mb-7">Vestry Intelligence</div>
          </ScrollReveal>

          <ScrollReveal delay={0.08}>
            <h1 className="text-[48px] md:text-[68px] lg:text-[76px] font-medium leading-[1.02] tracking-[-0.03em] text-zinc-900 text-balance">
              Now you have a&nbsp;CFO.
            </h1>
          </ScrollReveal>

          <ScrollReveal delay={0.18}>
            <p className="mt-7 text-[16px] md:text-[18px] text-zinc-600 leading-[1.6] tracking-[-0.01em] max-w-[52ch] mx-auto text-balance">
              Vestry keeps your books, answers the questions you would take to a private banker, and
              shows the working behind every number — for the price of a subscription, not a
              seven-figure minimum.
            </p>
          </ScrollReveal>

          <ScrollReveal delay={0.28}>
            <div className="mt-10 flex justify-center">
              <AccessForm id="hero-email" centered />
            </div>
            <p className="mt-6 text-[13px] text-zinc-400 tracking-tight">
              Private alpha — onboarding in small cohorts. Early users keep free access for life.
            </p>
          </ScrollReveal>
        </div>
      </div>
    </section>
  )
}
