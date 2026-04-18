import { motion } from 'framer-motion'
import { ScrollReveal } from './motion'

// Section 02 — three-act structure:
//   (a) Four tombstones, one per category of solution the reader has already tried.
//   (b) The line-by-line comparison table — Vestry as the only column with a clean sweep.
//   (c) Dark closing card. Vestry's stats are stated, not implied.

// ---------------------------------------------------------------------------
// (a) Tombstones — refreshed to map onto the four real categories below.
//     Each card is the strongest representative of that category, so dismissing
//     it dismisses the whole family.
// ---------------------------------------------------------------------------
interface Tombstone {
  name: string
  category: string
  verdict: string
  why: string
  detail: string
}

const tombstones: Tombstone[] = [
  {
    name: 'Monarch',
    category: 'Traditional budgeting',
    verdict: 'Categorizer, not advisor',
    why: 'Excellent at telling you what already happened.',
    detail:
      '94% category-accuracy is impressive — and useless when the question is "should I commit to this in Q3?" Monarch reports the past in beautiful charts; it does not argue about the future.',
  },
  {
    name: 'Origin',
    category: 'AI advisors',
    verdict: 'CFP-grade single LLM',
    why: 'One model, no second opinion, conflicted incentives.',
    detail:
      'Polished UX, real planners on call, but the AI is a single generation pass — no verifier, no auditable chain — and the platform earns when you route money into its own investing and tax rails.',
  },
  {
    name: 'Era',
    category: 'Agent-native bridges',
    verdict: 'A pipe to someone else\u2019s brain',
    why: 'Hands your ledger to ChatGPT and hopes for the best.',
    detail:
      'Smart architecture — but no verifier of its own, no skills you can teach, no scenario engine. Whatever Claude hallucinates, Era hallucinates. You inherit every weakness of the LLM you point at it.',
  },
  {
    name: 'ChatGPT',
    category: 'General LLMs',
    verdict: 'Smart, blind, forgetful',
    why: 'No memory of you, no link to your money.',
    detail:
      'Brilliant on the abstract, useless on the specific. Hallucinates rates, can\u2019t see your accounts, forgets you between sessions. A structural limit, not a version gap.',
  },
]

// ---------------------------------------------------------------------------
// (b) Comparison table data
// ---------------------------------------------------------------------------
interface ColumnDef {
  label: string
  examples: string
  isVestry?: boolean
}

const columns: ColumnDef[] = [
  { label: 'Traditional budgeting', examples: 'Monarch · YNAB' },
  { label: 'AI finance apps', examples: 'Origin · Era' },
  { label: 'General LLMs', examples: 'ChatGPT · Claude' },
  { label: 'Vestry', examples: '—', isVestry: true },
]

// A "Cell" is either a check (●) or a small editorial label.
// We keep the vocabulary tight: every label is at most two words and reads as
// an accusation, not a feature gap.
type Cell = { kind: 'check' } | { kind: 'label'; text: string } | { kind: 'dash' }
const C: Cell = { kind: 'check' }
const D: Cell = { kind: 'dash' }
const L = (text: string): Cell => ({ kind: 'label', text })

interface TableRow {
  num: string
  dim: string
  sub: string
  cells: [Cell, Cell, Cell, Cell] // traditional, ai apps, llm, vestry
}

const rows: TableRow[] = [
  {
    num: '01',
    dim: 'Reads your real ledger, live',
    sub: 'Not training data. Not last week\u2019s export.',
    cells: [C, C, L('stale'), C],
  },
  {
    num: '02',
    dim: 'Reasoning, not reporting',
    sub: 'Answers "should I", not "what happened".',
    cells: [L('report only'), L('partial'), L('ungrounded'), C],
  },
  {
    num: '03',
    dim: 'Cites every number',
    sub: 'Click any figure, see the source row.',
    cells: [L('n/a'), D, L('hallucinates'), C],
  },
  {
    num: '04',
    dim: 'Verifier challenges its own answer',
    sub: 'A second agent recomputes and rejects.',
    cells: [D, D, D, C],
  },
  {
    num: '05',
    dim: 'Stress-test scenarios',
    sub: 'Monte Carlo, what-if forks, on demand.',
    cells: [D, D, D, C],
  },
  {
    num: '06',
    dim: 'Teachable rules',
    sub: 'Skills load conditionally per user, per route.',
    cells: [L('rigid'), D, L('one-shot'), C],
  },
  {
    num: '07',
    dim: 'Nothing to sell you',
    sub: 'No commission, no cash advance, no fee skim.',
    cells: [C, L('conflicted'), C, C],
  },
]

// ---------------------------------------------------------------------------
// (c) Cell renderer — small, monospaced-feeling marks
// ---------------------------------------------------------------------------
function CellMark({ cell, isVestry }: { cell: Cell; isVestry: boolean }) {
  if (cell.kind === 'check') {
    return (
      <span
        className={`inline-block w-[7px] h-[7px] rounded-full ${
          isVestry ? 'bg-[#f5f4f0]' : 'bg-zinc-900'
        }`}
        aria-label="supported"
      />
    )
  }
  if (cell.kind === 'dash') {
    return (
      <span
        className={`inline-block w-3 h-px ${isVestry ? 'bg-zinc-500' : 'bg-zinc-300'}`}
        aria-label="not supported"
      />
    )
  }
  return (
    <span
      className={`text-[10px] tracking-tight ${
        isVestry ? 'text-zinc-400' : 'text-zinc-500'
      } font-mono lowercase whitespace-nowrap`}
    >
      {cell.text}
    </span>
  )
}

// ---------------------------------------------------------------------------
// Section
// ---------------------------------------------------------------------------
export function MarketGapSection() {
  return (
    <section id="gap" className="py-32 md:py-44 px-6 md:px-12 bg-[#f5f4f0]">
      <div className="max-w-[1400px] mx-auto">
        <ScrollReveal>
          <div className="flex items-center gap-4 mb-10">
            <span className="text-[11px] text-zinc-400 tracking-tight">02</span>
            <div className="w-12 h-px bg-zinc-300/60" />
            <span className="text-[11px] text-zinc-400 tracking-tight">why nothing fits</span>
          </div>
        </ScrollReveal>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-12 lg:gap-16 mb-20">
          <div className="lg:col-span-5">
            <ScrollReveal>
              <h2 className="text-4xl md:text-6xl lg:text-[4rem] font-sans tracking-tighter text-zinc-900 leading-[1.02]">
                You already tried
                <br />
                <span className="text-zinc-400">all four.</span>
              </h2>
            </ScrollReveal>
          </div>
          <div className="lg:col-span-6 lg:col-start-7">
            <ScrollReveal delay={0.1}>
              <p className="text-[16px] md:text-[18px] text-zinc-600 font-light leading-[1.7] tracking-tight">
                The categorizer reports the past. The polished AI advisor is one LLM with conflicted
                incentives. The agent-native bridge inherits every weakness of the LLM you point at
                it. ChatGPT has no memory of you. Vestry was built to be the answer none of them
                are.
              </p>
            </ScrollReveal>
          </div>
        </div>

        {/* (a) Four tombstones */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-px bg-zinc-200/70 border border-zinc-200/70">
          {tombstones.map((t, i) => (
            <ScrollReveal key={t.name} delay={i * 0.08}>
              <div className="bg-[#f5f4f0] p-7 md:p-8 h-full flex flex-col justify-between min-h-[320px]">
                <div>
                  <div className="flex items-baseline justify-between mb-6">
                    <span className="text-[10px] text-zinc-400 tracking-tight uppercase">
                      {t.category}
                    </span>
                    <span className="text-[10px] text-zinc-400 tracking-tight tabular-nums">
                      0{i + 1}
                    </span>
                  </div>
                  <h3 className="text-2xl md:text-[28px] font-sans tracking-tight text-zinc-900 mb-2 line-through decoration-zinc-300 decoration-1">
                    {t.name}
                  </h3>
                  <p className="text-[12px] text-zinc-500 tracking-tight mb-5">{t.verdict}</p>
                </div>
                <div className="space-y-2">
                  <p className="text-[13px] text-zinc-800 font-light tracking-tight leading-relaxed">
                    {t.why}
                  </p>
                  <p className="text-[12px] text-zinc-500 font-light tracking-tight leading-relaxed">
                    {t.detail}
                  </p>
                </div>
              </div>
            </ScrollReveal>
          ))}
        </div>

        {/* Transition into the table */}
        <ScrollReveal delay={0.2}>
          <div className="mt-28 md:mt-36 mb-10 md:mb-14 grid grid-cols-1 lg:grid-cols-12 gap-8 items-end">
            <div className="lg:col-span-7">
              <div className="flex items-center gap-4 mb-6">
                <span className="text-[11px] text-zinc-400 tracking-tight">02 · b</span>
                <div className="w-12 h-px bg-zinc-300/60" />
                <span className="text-[11px] text-zinc-400 tracking-tight">line by line</span>
              </div>
              <h3 className="text-3xl md:text-5xl lg:text-[3.5rem] font-sans tracking-tighter text-zinc-900 leading-[1.05]">
                Or, look at the math.
              </h3>
            </div>
            <div className="lg:col-span-4 lg:col-start-9">
              <p className="text-[14px] md:text-[15px] text-zinc-500 font-light tracking-tight leading-[1.7]">
                Seven dimensions. Three categories of incumbent. One column with nothing to hide.
              </p>
            </div>
          </div>
        </ScrollReveal>

        {/* (b) Comparison table */}
        <ScrollReveal delay={0.15}>
          <div className="overflow-x-auto -mx-6 md:mx-0 px-6 md:px-0">
            <div
              className="border-t border-b border-zinc-300/70 min-w-[760px] md:min-w-0"
              role="table"
              aria-label="How Vestry compares to the three categories of incumbent"
            >
              {/* Header row */}
              <div
                className="grid grid-cols-[minmax(220px,2.2fr)_repeat(4,minmax(140px,1fr))] items-stretch"
                role="row"
              >
                <div
                  className="px-5 md:px-7 py-7 md:py-9 border-b border-zinc-300/70"
                  role="columnheader"
                >
                  <span className="text-[10px] text-zinc-400 tracking-tight uppercase font-mono">
                    dimension
                  </span>
                </div>
                {columns.map((col, idx) => {
                  const isLast = idx === columns.length - 1
                  return (
                    <div
                      key={col.label}
                      role="columnheader"
                      className={`px-4 md:px-5 py-7 md:py-9 border-b border-zinc-300/70 border-l border-zinc-200/70 ${
                        col.isVestry ? 'bg-zinc-950 border-zinc-950' : ''
                      } ${isLast ? '' : ''}`}
                    >
                      <div
                        className={`text-[11px] md:text-[12px] tracking-tight leading-tight mb-1 ${
                          col.isVestry
                            ? 'text-[#f5f4f0]'
                            : 'text-zinc-700 line-through decoration-zinc-300 decoration-1'
                        }`}
                      >
                        {col.label}
                      </div>
                      <div
                        className={`text-[10px] tracking-tight font-mono ${
                          col.isVestry ? 'text-zinc-500' : 'text-zinc-400'
                        }`}
                      >
                        {col.isVestry ? 'the answer' : col.examples}
                      </div>
                    </div>
                  )
                })}
              </div>

              {/* Body rows */}
              {rows.map((row, rowIdx) => (
                <motion.div
                  key={row.num}
                  role="row"
                  initial={{ opacity: 0, y: 12 }}
                  whileInView={{ opacity: 1, y: 0 }}
                  viewport={{ once: true, margin: '-40px' }}
                  transition={{
                    duration: 0.6,
                    delay: rowIdx * 0.06,
                    ease: [0.25, 0.1, 0.25, 1],
                  }}
                  className="grid grid-cols-[minmax(220px,2.2fr)_repeat(4,minmax(140px,1fr))] items-stretch border-t border-zinc-200/70 first:border-t-0"
                >
                  {/* Dimension label cell */}
                  <div className="px-5 md:px-7 py-6 md:py-7" role="rowheader">
                    <div className="flex items-baseline gap-3 mb-1">
                      <span className="text-[10px] text-zinc-400 tracking-tight tabular-nums font-mono">
                        {row.num}
                      </span>
                      <span className="text-[14px] md:text-[15px] text-zinc-900 tracking-tight font-light leading-tight">
                        {row.dim}
                      </span>
                    </div>
                    <p className="text-[12px] text-zinc-500 font-light tracking-tight leading-relaxed pl-7">
                      {row.sub}
                    </p>
                  </div>

                  {/* 4 competitor cells */}
                  {row.cells.map((cell, colIdx) => {
                    const col = columns[colIdx]
                    const isVestry = !!col.isVestry
                    return (
                      <div
                        key={`${row.num}-${col.label}`}
                        role="cell"
                        className={`px-4 md:px-5 py-6 md:py-7 border-l border-zinc-200/70 flex items-center justify-center ${
                          isVestry ? 'bg-zinc-950 border-zinc-950' : ''
                        }`}
                      >
                        <CellMark cell={cell} isVestry={isVestry} />
                      </div>
                    )
                  })}
                </motion.div>
              ))}
            </div>
          </div>
        </ScrollReveal>

        {/* Caption under the table — small print honesty */}
        <ScrollReveal delay={0.2}>
          <p className="mt-6 text-[11px] text-zinc-400 font-light tracking-tight max-w-[760px]">
            Categories assessed against the most-cited representative product as of 2026 release
            notes. ● = native capability, — = absent, lowercase labels = present-but-compromised.
            Vestry self-rates against published benchmarks; we will publish the methodology.
          </p>
        </ScrollReveal>

        {/* (c) The dark closing card — Vestry stated, not implied */}
        <ScrollReveal delay={0.25}>
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ duration: 1.0, ease: [0.25, 0.1, 0.25, 1], delay: 0.3 }}
            className="mt-16 bg-zinc-950 text-[#f5f4f0] p-10 md:p-14 flex flex-col md:flex-row items-start md:items-center justify-between gap-8"
          >
            <div className="flex-1">
              <div className="flex items-baseline gap-3 mb-4">
                <span className="text-[10px] text-zinc-500 tracking-tight uppercase">
                  the column nobody built
                </span>
                <span className="text-[10px] text-zinc-500 tracking-tight tabular-nums">05</span>
              </div>
              <h3 className="text-3xl md:text-[40px] font-sans tracking-tight mb-4 leading-[1.1]">
                Vestry
              </h3>
              <p className="text-[14px] md:text-[15px] text-zinc-400 font-light leading-relaxed max-w-[52ch] tracking-tight">
                Generator and verifier in series. Every figure cites a row in your ledger. Skills
                you teach it once. No product to sell you, no advance to push, no commission to
                hide.
              </p>
            </div>
            <div className="flex gap-8 md:gap-10 text-right shrink-0">
              <div>
                <div className="text-3xl md:text-4xl font-light tabular-nums text-[#f5f4f0]">
                  $0
                </div>
                <div className="text-[10px] text-zinc-500 mt-1 tracking-tight">minimum AUM</div>
              </div>
              <div>
                <div className="text-3xl md:text-4xl font-light tabular-nums text-[#f5f4f0]">
                  &lt;15s
                </div>
                <div className="text-[10px] text-zinc-500 mt-1 tracking-tight">to first answer</div>
              </div>
            </div>
          </motion.div>
        </ScrollReveal>
      </div>
    </section>
  )
}
