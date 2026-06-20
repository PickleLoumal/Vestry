import { ScrollReveal, ScrollText } from './motion'

/**
 * Dark interlude — one statement, scroll-revealed word by word. The single
 * dark band on an otherwise white page, so it reads as the thesis.
 */

const STATEMENT =
  'Most AI will say anything about your money. Vestry can’t. Every number is computed by code against your ledger, cited to the record it came from, and verified against your ledger before you read it. The AI supplies the judgment — never the arithmetic.'

export function ManifestoSection() {
  return (
    <section data-landing-nav-theme="dark" className="bg-zinc-950 px-6 md:px-12 py-28 md:py-40">
      <div className="max-w-[960px] mx-auto">
        <ScrollReveal>
          <div className="text-[13px] tracking-tight text-zinc-500 mb-8">Why it can be trusted</div>
        </ScrollReveal>
        <ScrollText
          text={STATEMENT}
          className="text-[28px] md:text-[40px] lg:text-[46px] font-medium leading-[1.25] tracking-[-0.025em] text-zinc-100"
        />
        <ScrollReveal delay={0.1}>
          <p className="mt-10 text-[13px] text-zinc-500 tracking-tight">
            Dual-core by design: a deterministic ledger for the numbers, a reasoning layer for the
            advice. Neither can do the other’s job.
          </p>
        </ScrollReveal>
      </div>
    </section>
  )
}
