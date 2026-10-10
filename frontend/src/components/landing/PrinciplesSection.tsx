import academicFoundationsBgUrl from '@/assets/landing/academic-foundations-bg.png'
import deterministicCoreBgUrl from '@/assets/landing/deterministic-core-bg.png'
import dynamicProcessBgUrl from '@/assets/landing/dynamic-process-bg.png'
import harnessBgUrl from '@/assets/landing/harness-bg.png'
import livingProfileBgUrl from '@/assets/landing/living-profile-bg.png'
import { cn } from '@/lib/utils'
import type { CSSProperties } from 'react'
import { useState } from 'react'
import { ScrollReveal } from './motion'

const EASE = 'cubic-bezier(0.25, 0.1, 0.25, 1)'

interface Principle {
  title: string
  body: string
  /** Explicit placement on the 6-col × 3-row bento grid. */
  area: CSSProperties
  /** Photo background + inverted text styling. */
  bg?: 'deterministic' | 'dynamic' | 'living' | 'academic' | 'harness'
}

const principles: Principle[] = [
  {
    title: 'Deterministic at the core.',
    body: 'AI excels at reasoning but struggles with exact numbers. Vestry isolates deterministic calculations within a structured ledger, ensuring your financial analysis is always anchored in absolute mathematical truth.',
    area: { gridColumn: '1 / 5', gridRow: '1 / 3' },
    bg: 'deterministic',
  },
  {
    title: 'Finance is a dynamic process.',
    body: 'Wealth is a continuous flow, not a series of static snapshots. Vestry models your balance sheet as a dynamic system, projecting how daily capital movements and future commitments alter your long-term compounding path.',
    area: { gridColumn: '5 / 7', gridRow: '1 / 2' },
    bg: 'dynamic',
  },
  {
    title: 'A living financial profile.',
    body: 'Vestry continuously refines your financial profile from your real decisions and habits, building a personalized context that grows more accurate over time.',
    area: { gridColumn: '5 / 7', gridRow: '2 / 3' },
    bg: 'living',
  },
  {
    title: 'Academic-grade foundations.',
    body: 'No generic rules of thumb. Vestry integrates advanced financial economics and decision science into system-level rules, backing your planning with professional-grade rigor.',
    area: { gridColumn: '1 / 4', gridRow: '3 / 4' },
    bg: 'academic',
  },
  {
    title: 'Harness designed for finance.',
    body: 'A language model is only a reasoning engine; the harness is what turns it into reliable action. Vestry wraps the AI in a custom control scaffold, restricting its operations to audited tools with strict financial constraints.',
    area: { gridColumn: '4 / 7', gridRow: '3 / 4' },
    bg: 'harness',
  },
]

/** Empty spacer matching former icon footprint (28px bg tiles, 24px plain). */
function IconSpacer({ large }: { large?: boolean }) {
  return <div aria-hidden className={cn('mb-auto shrink-0', large ? 'size-7' : 'size-6')} />
}

/** Resolve the bento's column/row track sizes for the active tile. The active
 *  tile's tracks are boosted so it grows while siblings are squeezed; the grid
 *  (and therefore the container) keeps the same overall size. */
function getGridTracks(active: number): { columns: string; rows: string } {
  const col = [1, 1, 1, 1, 1, 1]
  const row = [1, 1, 0.92]
  const boost = (arr: number[], from: number, to: number, f: number) => {
    for (let i = from; i < to; i++) arr[i] *= f
  }

  switch (active) {
    case 0: // feature — cols 1-4, rows 1-2
      boost(col, 0, 4, 1.42)
      boost(row, 0, 2, 1.2)
      break
    case 1: // motion — cols 5-6, row 1
      boost(col, 4, 6, 1.85)
      boost(row, 0, 1, 2.1)
      break
    case 2: // decisions — cols 5-6, row 2
      boost(col, 4, 6, 1.85)
      boost(row, 1, 2, 2.1)
      break
    case 3: // academic — cols 1-3, row 3
      boost(col, 0, 3, 1.6)
      boost(row, 2, 3, 2.2)
      break
    case 4: // harness — cols 4-6, row 3
      boost(col, 3, 6, 1.6)
      boost(row, 2, 3, 2.2)
      break
  }

  return {
    columns: col.map((v) => `${v.toFixed(3)}fr`).join(' '),
    rows: row.map((v) => `${v.toFixed(3)}fr`).join(' '),
  }
}

function TileBackground({
  variant,
}: {
  variant: 'deterministic' | 'dynamic' | 'living' | 'academic' | 'harness'
}) {
  const src = {
    deterministic: deterministicCoreBgUrl,
    dynamic: dynamicProcessBgUrl,
    living: livingProfileBgUrl,
    academic: academicFoundationsBgUrl,
    harness: harnessBgUrl,
  }[variant]

  const overlay = {
    deterministic: 'from-zinc-950/78 via-zinc-950/45 to-zinc-950/15',
    dynamic: 'from-zinc-950/80 via-zinc-950/35 to-sky-100/25',
    living: 'from-zinc-950/82 via-amber-950/38 to-amber-100/18',
    academic: 'from-zinc-950/92 via-zinc-950/55 to-background/5',
    harness: 'from-zinc-950/82 via-zinc-950/50 to-surface-strong/15',
  }[variant]

  const objectPosition = {
    deterministic: 'center',
    dynamic: 'center 42%',
    living: 'center 68%',
    academic: 'center center',
    harness: 'center 55%',
  }[variant]

  return (
    <>
      <img
        src={src}
        alt=""
        aria-hidden
        className="pointer-events-none absolute inset-0 size-full object-cover"
        style={{ objectPosition }}
      />
      <div
        aria-hidden
        className={cn('pointer-events-none absolute inset-0 bg-gradient-to-t', overlay)}
      />
    </>
  )
}

function BentoTile({
  p,
  active,
  onActivate,
}: {
  p: Principle
  active: boolean
  onActivate: () => void
}) {
  const hasBg = Boolean(p.bg)

  return (
    <button
      type="button"
      onMouseEnter={onActivate}
      onFocus={onActivate}
      style={p.area}
      className={cn(
        'group relative flex min-h-0 min-w-0 flex-col overflow-hidden rounded-[20px] p-7 text-left outline-none md:p-8',
        hasBg
          ? 'text-white'
          : cn(
              'ring-1 transition-colors',
              active ? 'bg-muted ring-border/80' : 'bg-surface-soft ring-border/60'
            )
      )}
    >
      {p.bg ? <TileBackground variant={p.bg} /> : null}

      <div className="relative z-10 flex h-full flex-col">
        <IconSpacer large={hasBg} />

        <div className="mt-6 flex flex-col">
          <h3
            className={cn(
              'font-semibold leading-[1.18] tracking-[-0.02em]',
              hasBg && p.bg === 'deterministic'
                ? 'text-[24px] md:text-[32px]'
                : 'text-[18px] md:text-[20px]'
            )}
          >
            {p.title}
          </h3>

          <div
            className="grid transition-all"
            style={{
              gridTemplateRows: active ? '1fr' : '0fr',
              opacity: active ? 1 : 0,
              marginTop: active ? '0.75rem' : 0,
              transition: `grid-template-rows 550ms ${EASE}, opacity 450ms ${EASE}, margin-top 550ms ${EASE}`,
            }}
          >
            <div className="overflow-hidden">
              <p
                className={cn(
                  'w-[clamp(240px,24vw,460px)] text-left font-semibold leading-[1.18] tracking-[-0.02em]',
                  hasBg
                    ? 'text-[18px] text-white/65 md:text-[20px]'
                    : 'text-[18px] text-subtle md:text-[20px]'
                )}
              >
                {p.body}
              </p>
            </div>
          </div>
        </div>
      </div>
    </button>
  )
}

/** Mobile fallback: simple stacked cards with all content visible. */
function StackedCard({ p }: { p: Principle }) {
  const hasBg = Boolean(p.bg)

  return (
    <div
      className={cn(
        'relative flex flex-col overflow-hidden rounded-[20px] p-7',
        hasBg ? 'text-white' : 'bg-surface-soft text-foreground ring-1 ring-border/60'
      )}
    >
      {p.bg ? <TileBackground variant={p.bg} /> : null}
      <div className="relative z-10 flex flex-col">
        <div aria-hidden className="mb-8 size-6 shrink-0" />
        <h3 className="text-[18px] font-semibold leading-[1.18] tracking-[-0.02em]">{p.title}</h3>
        <p
          className={cn(
            'mt-3 text-[18px] font-semibold leading-[1.18] tracking-[-0.02em]',
            hasBg ? 'text-white/65' : 'text-subtle'
          )}
        >
          {p.body}
        </p>
      </div>
    </div>
  )
}

export function PrinciplesSection() {
  const [active, setActive] = useState(0)
  const tracks = getGridTracks(active)

  return (
    <section className="landing-icomat-cover-section bg-background px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1700px] mx-auto">
        <ScrollReveal>
          <div className="scroll-mt-24 grid grid-cols-1 gap-8 md:grid-cols-[0.9fr_1.35fr] md:gap-14">
            <h2 className="text-[20px] font-semibold leading-[1.18] tracking-[-0.02em] text-foreground text-balance md:text-[24px]">
              Financial Intelligence
            </h2>
            <p className="w-full text-[20px] font-semibold leading-[1.18] tracking-[-0.02em] text-foreground md:text-[24px]">
              Empowering prudent wealth managers with academic-grade financial engineering. Vestry
              combines advanced reasoning with structured precision to back your serious decisions.
            </p>
          </div>
        </ScrollReveal>

        {/* Desktop: bento grid that re-flows on hover (active tile grows, siblings squeeze) */}
        <ScrollReveal>
          <div
            className="mt-28 hidden h-[720px] gap-4 md:mt-36 md:grid"
            style={{
              gridTemplateColumns: tracks.columns,
              gridTemplateRows: tracks.rows,
              transition: `grid-template-columns 600ms ${EASE}, grid-template-rows 600ms ${EASE}`,
            }}
          >
            {principles.map((p, i) => (
              <BentoTile
                key={p.title}
                p={p}
                active={active === i}
                onActivate={() => setActive(i)}
              />
            ))}
          </div>
        </ScrollReveal>

        {/* Mobile: stacked cards */}
        <div className="mt-20 grid grid-cols-1 gap-4 sm:grid-cols-2 md:hidden">
          {principles.map((p) => (
            <StackedCard key={p.title} p={p} />
          ))}
        </div>
      </div>
    </section>
  )
}
