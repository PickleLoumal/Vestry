import { motion } from 'framer-motion'
import { ScrollReveal, StaggerReveal, Counter } from './motion'
import { Icon, Icons } from '../common'

const tiers = [
  {
    name: 'member',
    price: 29,
    desc: 'For early stage tracking.',
    features: ['Smart Ledger', 'Bank Sync'],
    cta: 'join waitlist',
    featured: false,
    disabled: false,
  },
  {
    name: 'partner',
    price: 99,
    desc: 'Full intelligence suite.',
    features: ['All 4 Agents', 'Weekly Memo', 'Tax Engine'],
    cta: 'request access',
    featured: true,
    disabled: false,
    badge: 'popular',
  },
  {
    name: 'sovereign',
    price: null,
    priceLabel: 'Custom',
    desc: 'Family office infrastructure.',
    features: ['Private Cloud', 'Multi-Entity'],
    cta: 'invite only',
    featured: false,
    disabled: true,
  },
]

export function PricingSection() {
  return (
    <section id="pricing" className="py-40 md:py-56 px-6 md:px-12">
      <div className="max-w-[1400px] mx-auto">
        {/* Section number */}
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-20">
            <span className="text-[11px] text-zinc-900/20 tracking-tight">
              04
            </span>
            <div className="w-12 h-px bg-zinc-900/10" />
            <span className="text-[11px] text-zinc-900/20 tracking-tight">
              membership
            </span>
          </div>
        </ScrollReveal>

        <ScrollReveal>
          <h2 className="text-5xl md:text-7xl font-sans tracking-tighter text-zinc-900 mb-6">
            Protocol access
          </h2>
        </ScrollReveal>
        <ScrollReveal delay={0.1}>
          <p className="text-xl text-zinc-900/25 max-w-lg leading-relaxed mb-24 font-light">
            SaaS for the platform. Compute credits for deep reasoning.
          </p>
        </ScrollReveal>

        <StaggerReveal staggerDelay={0.12} className="grid md:grid-cols-3 gap-6">
          {tiers.map((tier) => (
            <motion.div
              key={tier.name}
              whileHover={tier.disabled ? {} : { y: -6 }}
              transition={{ duration: 0.35, ease: [0.25, 0.1, 0.25, 1] }}
              className={`p-10 rounded-sm relative overflow-hidden transition-shadow ${
                tier.featured
                  ? 'bg-zinc-900 text-zinc-50 shadow-2xl shadow-zinc-900/20 scale-105 z-10'
                  : tier.disabled
                    ? 'border border-zinc-900/5 bg-white/30 opacity-70 hover:opacity-100'
                    : 'border border-zinc-900/10 bg-zinc-50 hover:shadow-lg hover:shadow-zinc-900/5'
              }`}
            >
              {tier.badge && (
                <div className="absolute top-0 right-0 bg-zinc-600 text-zinc-50 px-3 py-1 text-[10px] tracking-tight">
                  {tier.badge}
                </div>
              )}

              <div
                className={`text-[11px] tracking-tight mb-8 ${
                  tier.featured ? 'text-white/25' : 'text-zinc-900/25'
                }`}
              >
                {tier.name}
              </div>

              <div
                className={`text-4xl font-sans mb-2 tabular-nums ${
                  tier.featured ? 'text-zinc-50' : 'text-zinc-900'
                }`}
              >
                {tier.price !== null ? (
                  <>
                    $<Counter value={tier.price} />
                    <span className="text-sm opacity-30">/mo</span>
                  </>
                ) : (
                  tier.priceLabel
                )}
              </div>

              <p
                className={`text-sm mb-10 ${
                  tier.featured ? 'text-white/35' : 'text-zinc-900/35'
                }`}
              >
                {tier.desc}
              </p>

              <ul
                className={`space-y-3 text-sm mb-10 ${
                  tier.featured ? 'text-white/55' : 'text-zinc-900/45'
                }`}
              >
                {tier.features.map((f) => (
                  <li key={f} className="flex items-center gap-3">
                    <span
                      className={
                        tier.featured ? 'text-zinc-400' : 'text-zinc-600/40'
                      }
                    >
                      <Icon size={14}>{Icons.Check}</Icon>
                    </span>
                    {f}
                  </li>
                ))}
              </ul>

              <motion.button
                whileHover={tier.disabled ? {} : { scale: 1.02 }}
                whileTap={tier.disabled ? {} : { scale: 0.98 }}
                className={`w-full py-4 text-[12px] tracking-tight transition-colors ${
                  tier.featured
                    ? 'bg-zinc-600 text-white hover:bg-zinc-50 hover:text-zinc-900'
                    : tier.disabled
                      ? 'border border-zinc-900/8 text-zinc-900/25 cursor-not-allowed'
                      : 'border border-zinc-900/15 text-zinc-900 hover:bg-zinc-900 hover:text-zinc-50'
                }`}
              >
                {tier.cta}
              </motion.button>
            </motion.div>
          ))}
        </StaggerReveal>
      </div>
    </section>
  )
}
