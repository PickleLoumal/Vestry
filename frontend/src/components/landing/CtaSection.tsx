import { AccessForm, CONTACT_EMAIL } from './AccessForm'
import { ScrollReveal } from './motion'

export function CtaSection() {
  return (
    <section id="access" className="bg-white px-6 md:px-12 pt-16 pb-12">
      <div className="max-w-[1200px] mx-auto">
        <div className="bg-[#f6f6f4] rounded-[24px] px-8 md:px-14 py-14 md:py-20 text-center">
          <ScrollReveal>
            <h2 className="text-[34px] md:text-[48px] font-medium leading-[1.05] tracking-[-0.025em] text-zinc-900 text-balance max-w-[20ch] mx-auto">
              Money deserves judgment. Get both.
            </h2>
            <p className="mt-5 text-[15px] md:text-[16px] text-zinc-600 leading-[1.65] tracking-[-0.01em] max-w-[52ch] mx-auto">
              We onboard a small alpha cohort at a time, personally. Early users keep free access
              for life — in exchange we ask for honest, occasionally brutal feedback.
            </p>
          </ScrollReveal>
          <ScrollReveal delay={0.12}>
            <div className="mt-8 flex justify-center">
              <AccessForm id="footer-email" centered source="cta" />
            </div>
          </ScrollReveal>
        </div>

        {/* Footer */}
        <ScrollReveal delay={0.1}>
          <div className="mt-14 rule-top pt-8 pb-4 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
            <div className="text-[15px] font-medium tracking-tight text-zinc-900">Vestry</div>
            <p className="text-[12px] text-zinc-500 tracking-tight">
              Investor?{' '}
              <a
                href={`mailto:${CONTACT_EMAIL}?subject=Investor%20enquiry`}
                className="text-zinc-600 underline decoration-zinc-300 underline-offset-2 hover:text-zinc-900 transition-colors"
              >
                {CONTACT_EMAIL}
              </a>{' '}
              — we’ll send the deck.
            </p>
            <p className="text-[12px] text-zinc-400 tracking-tight">© 2026 Vestry · Hong Kong</p>
          </div>
        </ScrollReveal>
      </div>
    </section>
  )
}
