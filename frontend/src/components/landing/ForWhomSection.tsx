import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

// Four named personas. Each is the smallest, sharpest description of a real professional
// Vestry was built for. The intent is exclusion: if none of these are you, Vestry is not
// for you yet — and that is the point. Pain descriptions reflect lived reality; why_us
// claims describe the reasoning architecture, not table-stakes features.
interface Persona {
  id: string
  age: string
  role: string
  income: string
  pain: string
  question: string
  why_us: string
}

const personas: Persona[] = [
  {
    id: '01',
    age: '28–38',
    role: 'Tech IC with cross-border equity',
    income: 'Local salary · foreign-denominated equity',
    pain: 'Two currencies, two tax regimes, one spreadsheet that breaks every quarter.',
    question:
      '"If I exercise these options now, what does my net actually look like after a 12-month hold?"',
    why_us:
      'Models the tax position end-to-end, cites every assumption, and lets the verifier kill any number it cannot defend.',
  },
  {
    id: '02',
    age: '32–45',
    role: 'Cross-border family operator',
    income: 'Multi-jurisdiction household with dependents in another country',
    pain: 'Money flows across three or more countries each month. No app speaks all of them.',
    question:
      '"Can we afford international tuition for two kids if my partner takes eighteen months off?"',
    why_us:
      'Cross-jurisdiction cash-flow forecast. Scenario forks. Every projection cites the assumptions it depends on — change one, watch the answer move.',
  },
  {
    id: '03',
    age: '35–55',
    role: 'Lean founder / solo operator',
    income: 'Personal + one or two entities, irregular',
    pain: 'Salary is whatever the company can pay. Runway is whatever the company can earn.',
    question:
      '"How long can I personally stay solvent if revenue drops thirty percent next quarter?"',
    why_us:
      'Personal and entity ledgers in one mind. Burn rate, anomaly detection, runway projection, monthly memo — every figure traceable.',
  },
  {
    id: '04',
    age: '40–60',
    role: 'FIRE seeker, multi-asset edition',
    income: 'Wealthy enough to plan, not enough for a private banker',
    pain: 'Private banks want a seven-figure minimum. Robo-advisors do not model real property plus diversified equities.',
    question:
      '"Given my current rate, when can I quit — and how does that change if I sell the property in 2028?"',
    why_us:
      'Long-horizon Monte Carlo on your real assets, against your real tax assumptions, with the verifier flagging every soft estimate.',
  },
]

const not_for: string[] = [
  'People whose financial life fits inside a single budgeting app',
  'People who want a chatbot to crack jokes',
  'Anyone expecting fully automated bank syncing on day one',
  'Wealth advisors looking for white-label software',
]

export function ForWhomSection() {
  return (
    <section id="who" className="py-32 md:py-44 px-6 md:px-12 bg-zinc-950 text-[#f5f4f0]">
      <div className="max-w-[1400px] mx-auto">
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-10">
            <span className="text-[11px] text-zinc-500 tracking-tight">06</span>
            <div className="w-12 h-px bg-zinc-700" />
            <span className="text-[11px] text-zinc-500 tracking-tight">for whom</span>
          </div>
        </ScrollReveal>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-12 lg:gap-16 mb-20">
          <div className="lg:col-span-7">
            <ScrollReveal>
              <h2 className="text-4xl md:text-6xl lg:text-[4.5rem] font-sans tracking-tighter leading-[1.0]">
                We built this for
                <br />
                <span className="text-zinc-500">four kinds of person.</span>
              </h2>
            </ScrollReveal>
          </div>
          <div className="lg:col-span-5 flex items-end">
            <ScrollReveal delay={0.1}>
              <p className="text-[15px] md:text-[16px] text-zinc-400 font-light leading-[1.7] tracking-tight">
                Vestry is not for everyone. We picked a side. If you see yourself below, the alpha
                is yours. If not, the waitlist will notify you when the right moment arrives.
              </p>
            </ScrollReveal>
          </div>
        </div>

        {/* Four personas — quote-card layout */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-px bg-zinc-800 border border-zinc-800">
          {personas.map((p, i) => (
            <ScrollReveal key={p.id} delay={i * 0.1}>
              <motion.div
                whileHover={{ backgroundColor: 'rgb(24 24 27)' }}
                transition={{ duration: 0.3 }}
                className="bg-zinc-950 p-8 md:p-10 h-full flex flex-col justify-between min-h-[420px]"
              >
                <div>
                  <div className="flex items-baseline justify-between mb-7">
                    <span className="text-[10px] text-zinc-500 tracking-tight tabular-nums">
                      persona {p.id}
                    </span>
                    <span className="text-[10px] text-zinc-500 tracking-tight">{p.age}</span>
                  </div>
                  <h3 className="text-2xl md:text-[28px] font-sans tracking-tight text-[#f5f4f0] mb-2 leading-tight">
                    {p.role}
                  </h3>
                  <p className="text-[12px] text-zinc-500 tracking-tight mb-6 font-mono">
                    {p.income}
                  </p>
                  <p className="text-[14px] text-zinc-400 font-light leading-relaxed tracking-tight mb-6">
                    {p.pain}
                  </p>
                </div>

                <div className="border-t border-zinc-800 pt-6 space-y-4">
                  <div>
                    <div className="text-[10px] text-zinc-600 tracking-tight uppercase mb-2">
                      asks Vestry
                    </div>
                    <p className="text-[14px] text-[#f5f4f0] font-light leading-relaxed tracking-tight italic">
                      {p.question}
                    </p>
                  </div>
                  <div>
                    <div className="text-[10px] text-zinc-600 tracking-tight uppercase mb-2">
                      why us
                    </div>
                    <p className="text-[12px] text-zinc-400 font-light leading-relaxed tracking-tight">
                      {p.why_us}
                    </p>
                  </div>
                </div>
              </motion.div>
            </ScrollReveal>
          ))}
        </div>

        {/* Honest exclusion */}
        <ScrollReveal delay={0.3}>
          <div className="mt-16 grid grid-cols-1 md:grid-cols-12 gap-6 md:gap-10">
            <div className="md:col-span-3">
              <div className="text-[10px] text-zinc-500 tracking-tight uppercase">
                not yet for
              </div>
            </div>
            <div className="md:col-span-9">
              <ul className="space-y-2">
                {not_for.map((item) => (
                  <li
                    key={item}
                    className="text-[13px] text-zinc-500 font-light tracking-tight flex items-baseline gap-3"
                  >
                    <span className="text-zinc-700">×</span>
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </ScrollReveal>
      </div>
    </section>
  )
}
