import { DEMO_MEMORY } from './mockData'
import { ScrollReveal } from './motion'
import { AppWindow, BigTile, SectionTitle, SmallTile } from './primitives'

/**
 * The memory + Dream subsystem, given its own section. Two ideas, made
 * concrete: (1) a curated memory of who you are, reviewable and editable; and
 * (2) "Dream" — an overnight maintenance pass that keeps a living financial
 * profile sharp. Section titles and run fields mirror the real product
 * (`dream_profile.py` DREAM_PROFILE_SECTION_DEFS, `dream_models.py`
 * DreamRunSummary): five profile sections, ops proposed vs. applied, a gate.
 */

/** The five real Dream-profile sections, with short illustrative content. */
const DREAM_PROFILE: { title: string; content: string }[] = [
  {
    title: 'Cashflow Profile',
    content: 'Salary on the 9th, rent on the 1st. Roughly HK$32,400 average monthly burn.',
  },
  {
    title: 'Spending Pattern',
    content: 'Dining climbs ~40% in deadline weeks; travel clusters around March and October.',
  },
  {
    title: 'Risk/Constraint Profile',
    content: 'Risk-averse — keeps a six-month emergency buffer untouched.',
  },
  {
    title: 'Goals & Upcoming Events',
    content: 'Tokyo in March. Building an eight-month safety net by year end.',
  },
  {
    title: 'Evidence Boundary',
    content: 'Built only from your ledger and your own words — never assumed.',
  },
]

/** Recent overnight runs — ops proposed vs. applied, with one held at the gate. */
const DREAM_RUNS: { when: string; proposed: number; applied: number; gated?: boolean }[] = [
  { when: 'Last night · 03:12', proposed: 5, applied: 4 },
  { when: 'Jun 7 · 03:09', proposed: 3, applied: 3 },
  { when: 'Jun 4 · 03:14', proposed: 2, applied: 0, gated: true },
]

/** Curated memory rows by type — reviewable, editable, deletable. */
function CuratedMemoryVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3 mb-3.5">
        <span className="text-[11px] text-zinc-400 tracking-tight">What Vestry knows about you</span>
        <span className="text-[11px] text-zinc-400 tracking-tight">4 types</span>
      </div>
      <ul className="space-y-3">
        {DEMO_MEMORY.map((m) => (
          <li key={m.text} className="flex items-baseline gap-3">
            <span className="shrink-0 text-[10px] text-zinc-400 tracking-tight w-[84px]">
              {m.kind}
            </span>
            <span className="text-[12px] text-zinc-700 leading-[1.55] tracking-tight">{m.text}</span>
          </li>
        ))}
      </ul>
      <div className="mt-4 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Every line editable, every line deletable — the memory is yours
        </span>
      </div>
    </AppWindow>
  )
}

/** The living Dream financial profile — the five real sections. */
function DreamProfileVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3 mb-3.5">
        <span className="text-[12px] font-medium tracking-tight text-zinc-900">
          Dream financial profile
        </span>
        <span className="text-[11px] text-zinc-400 tracking-tight">rev. 14</span>
      </div>
      <ul className="space-y-3">
        {DREAM_PROFILE.map((s) => (
          <li key={s.title}>
            <div className="text-[12px] font-medium text-zinc-800 tracking-tight">{s.title}</div>
            <div className="text-[12px] text-zinc-600 leading-[1.55] tracking-tight">
              {s.content}
            </div>
          </li>
        ))}
      </ul>
    </AppWindow>
  )
}

/** Overnight maintenance run — status, last result, recent history with the gate. */
function DreamRunVignette() {
  return (
    <AppWindow>
      <div className="flex items-center gap-2.5 pb-3.5 border-b border-zinc-100">
        <span className="w-1.5 h-1.5 rounded-full bg-zinc-300" />
        <span className="text-[13px] font-medium tracking-tight text-zinc-900">
          Profile maintenance · idle
        </span>
        <span className="ml-auto text-[11px] text-zinc-400 tracking-tight">
          last run applied 4 of 5
        </span>
      </div>
      <ul className="divide-y divide-zinc-100">
        {DREAM_RUNS.map((r) => (
          <li key={r.when} className="flex items-baseline gap-3 py-2.5">
            <span
              className={`shrink-0 w-1.5 h-1.5 rounded-full translate-y-[-1px] ${
                r.gated ? 'bg-amber-500/90' : 'bg-emerald-600/80'
              }`}
            />
            <span className="text-[12px] text-zinc-700 tracking-tight">{r.when}</span>
            <span className="ml-auto shrink-0 text-[11px] text-zinc-500 tabular-nums tracking-tight">
              {r.gated
                ? `${r.proposed} proposed · held at gate`
                : `${r.applied} of ${r.proposed} changes applied`}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Runs while you sleep — proposes changes, applies the ones that pass the gate
        </span>
      </div>
    </AppWindow>
  )
}

export function MemoryDreamSection() {
  return (
    <section id="memory" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="It remembers — and sharpens itself overnight."
          sub="Vestry keeps a curated memory of who you are and a living financial profile of how your money behaves. Every night it reviews recent sessions, proposes changes, and applies the ones that pass — so it gets to know you without you managing it."
        />

        <div className="mt-12 grid grid-cols-1 lg:grid-cols-2 gap-5">
          <BigTile
            title="Memory, curated — not hoarded."
            body="Your risk tolerance, the rent date, the way deadlines move your spending. Kept as a short, typed memory you can read, edit or delete at any time — never an opaque pile of logs."
          >
            <CuratedMemoryVignette />
          </BigTile>
          <BigTile
            delay={0.06}
            title="A living financial profile."
            body="Five sections — cashflow, spending pattern, risk, goals, and the evidence behind each — kept current from your ledger and your own words. Every revision is versioned and reversible."
          >
            <DreamProfileVignette />
          </BigTile>
        </div>

        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-5">
          <SmallTile
            className="md:col-span-2"
            title="Overnight profile maintenance."
            body="“Dream” runs while you sleep: it inventories recent sessions, proposes profile edits, and applies the ones that clear an internal gate. The morning’s profile is sharper — and you can see exactly what changed."
          >
            <DreamRunVignette />
          </SmallTile>
          <SmallTile
            delay={0.06}
            title="Nothing slips in unseen."
            body="Every run logs what it proposed, what it applied, and what it held back. The profile is yours to audit and roll back, revision by revision."
          >
            <AppWindow>
              <div className="text-[11px] text-zinc-400 tracking-tight mb-3">
                The gate, last Thursday
              </div>
              <div className="space-y-2.5">
                {[
                  { label: 'Proposed', value: '2 edits' },
                  { label: 'Applied', value: '0' },
                  { label: 'Held for evidence', value: '2' },
                ].map((r) => (
                  <div key={r.label} className="flex items-baseline gap-3">
                    <span className="text-[12px] text-zinc-500 tracking-tight">{r.label}</span>
                    <span className="ml-auto text-[12px] text-zinc-900 tabular-nums tracking-tight">
                      {r.value}
                    </span>
                  </div>
                ))}
              </div>
              <div className="mt-3.5 pt-3 border-t border-zinc-100">
                <span className="text-[11px] text-zinc-500 tracking-tight">
                  No source, no change — the gate holds it back
                </span>
              </div>
            </AppWindow>
          </SmallTile>
        </div>
      </div>
    </section>
  )
}
