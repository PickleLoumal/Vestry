import { AnimatePresence, motion } from 'framer-motion'
import { useState } from 'react'
import { ScrollReveal } from './motion'

/** Ramp-style FAQ: single column, hairline rules, one-at-a-time accordion. */

const faqs = [
  {
    q: 'How is this different from a budgeting app?',
    a: 'A budgeting app reports what already happened. Vestry holds a real double-entry ledger and reasons over it — so instead of a pie chart of last month, you get an answer to “should I commit to this next quarter?”, computed from your actual position.',
  },
  {
    q: 'How is this different from asking ChatGPT about money?',
    a: 'A general chatbot has no link to your books, no memory of your situation, and will confidently invent a number. In Vestry, every figure is computed by code against your ledger, cited to the record it came from, and independently checked before the answer reaches you.',
  },
  {
    q: 'Will the AI hallucinate my numbers?',
    a: 'It can’t — by construction. The language model never produces a number; it can only quote figures computed by the ledger and the quantitative engines. A verification layer then audits every figure in the draft against its source record before the answer is released.',
  },
  {
    q: 'Can it spend or move my money?',
    a: 'No. Vestry is read-only by default. When it wants to record something on your behalf, two separate approvals stand in the way: you allow the action first, then you review the exact entries before anything posts. Nothing changes without you seeing it.',
  },
  {
    q: 'Does it connect to my bank?',
    a: 'Not yet — and we won’t pretend otherwise. Today you bring data in by typing a sentence, or by importing CSV statements; entries take seconds. Direct bank connections are on the roadmap once we can do them properly in our launch markets.',
  },
  {
    q: 'What does it cost?',
    a: 'Subscription only. No commissions, no product upsell, no selling your attention to whoever pays for it. The early alpha cohort keeps free access for life.',
  },
  {
    q: 'Where does my data live?',
    a: 'In a dedicated ledger database under your account. The AI reads it through controlled, logged queries — it cannot silently alter your records, and your books never train anyone else’s model.',
  },
  {
    q: 'How fast can I start?',
    a: 'Minutes. Add your accounts, type or import your recent activity, and ask your first question. The books get richer as you go — there is no weeks-long setup project.',
  },
]

function FaqRow({
  q,
  a,
  open,
  onToggle,
}: {
  q: string
  a: string
  open: boolean
  onToggle: () => void
}) {
  return (
    <div className="border-t border-zinc-200">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="w-full py-6 flex items-center justify-between gap-6 text-left group"
      >
        <span className="text-[15px] md:text-[16px] font-medium tracking-tight text-zinc-900 group-hover:text-zinc-600 transition-colors duration-200">
          {q}
        </span>
        <motion.span
          animate={{ rotate: open ? 45 : 0 }}
          transition={{ duration: 0.25, ease: [0.25, 0.1, 0.25, 1] }}
          className="shrink-0 w-7 h-7 rounded-full border border-zinc-300 flex items-center justify-center text-zinc-500 text-[15px] leading-none"
          aria-hidden
        >
          +
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {open ? (
          <motion.div
            key="answer"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.35, ease: [0.25, 0.1, 0.25, 1] }}
            className="overflow-hidden"
          >
            <p className="pb-7 pr-12 text-[14px] md:text-[15px] text-zinc-600 leading-[1.7] tracking-[-0.005em] max-w-[72ch]">
              {a}
            </p>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
}

export function FaqSection() {
  const [openIndex, setOpenIndex] = useState<number | null>(0)

  return (
    <section id="faq" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <ScrollReveal>
          <h2 className="text-[36px] md:text-[48px] font-medium leading-[1.05] tracking-[-0.025em] text-zinc-900 mb-12">
            The fair questions.
          </h2>
        </ScrollReveal>

        <ScrollReveal delay={0.08}>
          <div className="border-b border-zinc-200">
            {faqs.map((f, i) => (
              <FaqRow
                key={f.q}
                q={f.q}
                a={f.a}
                open={openIndex === i}
                onToggle={() => setOpenIndex(openIndex === i ? null : i)}
              />
            ))}
          </div>
        </ScrollReveal>
      </div>
    </section>
  )
}
