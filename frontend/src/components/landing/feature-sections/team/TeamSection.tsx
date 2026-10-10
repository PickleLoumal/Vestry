import { ScrollReveal } from '../../motion'
import { AppWindow, SectionTitle, SmallTile, UserBubble } from '../../primitives'
import { AGENTS, DEMO_MEMORY, DEMO_SKILL_WALL, TOOL_LOG_ROWS } from '../demo-data/team'

function ToolLogVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-subtle tracking-tight mb-3">
        Streaming live while it works
      </div>
      <ul className="space-y-2.5">
        {TOOL_LOG_ROWS.map((row) => (
          <li key={row.call} className="flex items-baseline gap-3 min-w-0">
            <span className="shrink-0 w-1 h-1 rounded-full bg-surface-strong translate-y-[-2px]" />
            <span className="text-[11px] font-mono text-strong tracking-tight truncate">
              {row.call}
            </span>
            <span className="ml-auto shrink-0 text-[11px] text-subtle tabular-nums tracking-tight">
              {row.result}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3.5 pt-3 border-t border-border-soft">
        <span className="text-[11px] text-muted-foreground tracking-tight">
          Every query, search and skill load — visible as it happens
        </span>
      </div>
    </AppWindow>
  )
}

function MemoryVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-subtle tracking-tight mb-3.5">
        What Vestry knows about you
      </div>
      <ul className="space-y-3">
        {DEMO_MEMORY.map((memory) => (
          <li key={memory.text} className="flex items-baseline gap-3">
            <span className="shrink-0 text-[10px] text-subtle tracking-tight uppercase w-[86px]">
              {memory.kind}
            </span>
            <span className="text-[12px] text-strong leading-[1.55] tracking-tight">
              {memory.text}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-4 pt-3 border-t border-border-soft">
        <span className="text-[11px] text-muted-foreground tracking-tight">
          Curated overnight — every line editable, every line deletable
        </span>
      </div>
    </AppWindow>
  )
}

function SkillsVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-subtle tracking-tight mb-3">
        86 expert skills · loaded only when relevant
      </div>
      <div className="flex flex-wrap gap-1.5">
        {DEMO_SKILL_WALL.slice(0, 14).map((id) => (
          <span
            key={id}
            className="text-[10px] font-mono text-muted-foreground bg-surface-soft border border-border/70 rounded px-1.5 py-0.5 tracking-tight"
          >
            {id}
          </span>
        ))}
        <span className="text-[10px] text-subtle px-1 py-0.5 tracking-tight">+ 72 more</span>
      </div>
      <div className="mt-3.5 pt-3 border-t border-border-soft">
        <span className="text-[11px] text-muted-foreground tracking-tight">
          Turn any skill off — the library is yours to control
        </span>
      </div>
    </AppWindow>
  )
}

function PipelineStrip() {
  return (
    <ScrollReveal>
      <div className="bg-warm-panel rounded-[20px] px-6 md:px-10 py-10 md:py-12">
        <div className="max-w-[620px] mx-auto">
          <UserBubble>
            Can I afford 10 days in Tokyo in March without touching the emergency fund?
          </UserBubble>
        </div>
        <div className="flex justify-center my-5" aria-hidden>
          <div className="w-px h-7 bg-surface-strong" />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {AGENTS.map((agent, i) => (
            <ScrollReveal key={agent.name} delay={0.06 * i}>
              <div className="h-full bg-background rounded-2xl ring-1 ring-foreground/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] p-5 flex flex-col">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[15px] font-medium text-foreground tracking-[-0.01em]">
                    {agent.name}
                  </span>
                  <span className="text-[11px] text-subtle tabular-nums">0{i + 1}</span>
                </div>
                <p className="mt-1.5 text-[13px] text-strong tracking-tight flex-1">
                  {agent.role}
                </p>
                <div className="mt-4 pt-3 border-t border-border-soft">
                  <span className="text-[11px] font-mono text-muted-foreground tracking-tight">
                    {agent.sample}
                  </span>
                </div>
              </div>
            </ScrollReveal>
          ))}
        </div>
        <ScrollReveal delay={0.2}>
          <p className="mt-6 text-center text-[12px] text-muted-foreground tracking-tight">
            Researched, computed, verified, then written — the way a family office would do it.
          </p>
        </ScrollReveal>
      </div>
    </ScrollReveal>
  )
}

export function TeamSection() {
  return (
    <section id="team" className="bg-background px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="One question. A whole team."
          sub="Every question is researched, computed, verified and then written up — each step a different specialist, all of them visible while they work."
        />

        <div className="mt-12">
          <PipelineStrip />
        </div>

        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-5">
          <SmallTile
            title="Memory it keeps about you."
            body="Your risk tolerance, the rent date, the goals you care about — remembered, curated overnight, and fully yours to edit."
          >
            <MemoryVignette />
          </SmallTile>
          <SmallTile
            delay={0.06}
            title="Skills it can call on."
            body="When a question needs a specialist, Vestry pulls the right playbook from a library of 86 — and tells you which one it used."
          >
            <SkillsVignette />
          </SmallTile>
          <SmallTile
            delay={0.12}
            title="You watch every step."
            body="Ledger queries, web searches, skill loads — streamed live as they happen. No black box between question and answer."
          >
            <ToolLogVignette />
          </SmallTile>
        </div>
      </div>
    </section>
  )
}
