import { ScrollReveal, StaggerReveal } from './motion'

/**
 * Ramp "customers are proof" analog — dark cards, huge numerals. Real product
 * counts, verified against the codebase: 0 = the LLM never produces a number
 * (dual-core design); 4 = Scout/Quant/Guardian/Strategist; 86 =
 * `vestry/runtime/skills/library/` SKILL.md count; 178 = entries in
 * `frontend/src/shared/currency-codes.json` (ISO 4217 catalog).
 */
const stats = [
  {
    value: '0',
    label: 'numbers invented by the language model',
    detail: 'Dual-core by design',
  },
  {
    value: '4',
    label: 'specialists on every question you ask',
    detail: 'Scout · Quant · Guardian · Strategist',
  },
  {
    value: '86',
    label: 'expert skills, loaded when relevant',
    detail: 'Each one yours to switch off',
  },
  {
    value: '178',
    label: 'currencies in one multi-FX ledger',
    detail: 'Executed rates, no silent conversions',
  },
]

export function StatsSection() {
  return (
    <section className="bg-white px-6 md:px-12 py-20 md:py-24">
      <div className="max-w-[1200px] mx-auto">
        <ScrollReveal>
          <h2 className="text-[36px] md:text-[48px] font-medium leading-[1.05] tracking-[-0.025em] text-zinc-900 max-w-[20ch] text-balance">
            Built, shipped, countable.
          </h2>
        </ScrollReveal>
        <StaggerReveal
          staggerDelay={0.07}
          className="mt-12 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4"
        >
          {stats.map((s) => (
            <div
              key={s.label}
              className="bg-zinc-950 rounded-[20px] p-6 md:p-7 min-h-[240px] md:min-h-[280px] flex flex-col"
            >
              <div className="text-[11px] text-zinc-500 tracking-tight">{s.detail}</div>
              <div className="mt-auto">
                <div className="text-[64px] md:text-[76px] font-medium text-white tabular-nums tracking-[-0.04em] leading-none">
                  {s.value}
                </div>
                <div className="mt-3 text-[13px] text-zinc-400 tracking-tight leading-snug max-w-[24ch]">
                  {s.label}
                </div>
              </div>
            </div>
          ))}
        </StaggerReveal>
        <ScrollReveal delay={0.2}>
          <p className="mt-6 text-[12px] text-zinc-400 tracking-tight">
            Counts from the shipped product, not projections.
          </p>
        </ScrollReveal>
      </div>
    </section>
  )
}
