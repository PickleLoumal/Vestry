import { MonthlyPaceCard } from '@/components/budgeting/MonthlyPaceCard'
import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'

import { ScrollReveal } from '../../motion'
import { AppWindow, FeatureBlock, SectionTitle, SmallTile } from '../../primitives'
import {
  BUDGET_APPROVAL_DEMO,
  BUDGET_PACE_FILLED,
  BUDGET_PACE_MARKER,
  BUDGET_PACE_TICKS,
  BUDGET_RISK_DEMO,
  BUDGET_SCENARIOS,
  BUDGET_SCENARIO_SCOPES,
  BUDGET_STATS_FOOTER,
  BUDGET_STAT_ROWS,
  DEMO_APPROVAL_PACE_PLAN,
  DEMO_BUDGET_FACTS,
  DEMO_BUDGET_GROUP,
  DEMO_BUDGET_VERIFICATIONS,
} from '../demo-data/budget'

const noop = () => undefined

function BudgetApprovalPaceCard() {
  return (
    <ScrollReveal delay={0.03}>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1fr)] lg:items-end">
        <div className="rounded-[20px] bg-[#f4f2f0] px-5 py-14 md:px-10 md:py-20">
          <div className="mx-auto max-w-[540px]">
            <div className="rounded-[18px] bg-white px-5 py-5 shadow-[0_18px_50px_-34px_rgba(0,0,0,0.35)] ring-1 ring-zinc-900/[0.04]">
              <div className="flex items-center justify-between gap-4 border-b border-zinc-100 pb-4">
                <div className="min-w-0">
                  <p className="truncate text-[17px] font-medium tracking-tight text-zinc-950">
                    {BUDGET_APPROVAL_DEMO.title}
                  </p>
                  <p className="mt-1 text-[12px] tracking-tight text-zinc-500">
                    {BUDGET_APPROVAL_DEMO.subtitle}
                  </p>
                </div>
                <p className="shrink-0 text-[17px] font-normal tracking-tight text-zinc-500 tabular-nums">
                  {BUDGET_APPROVAL_DEMO.amount}
                </p>
              </div>
              <p className="mt-5 text-[24px] font-medium leading-[1.08] tracking-[-0.025em] text-zinc-950">
                {BUDGET_APPROVAL_DEMO.headline}
              </p>
              <MonthlyPaceCard
                plan={DEMO_APPROVAL_PACE_PLAN}
                className="mt-5 border-transparent bg-transparent px-0 pb-0 shadow-none"
              />
            </div>
          </div>
        </div>

        <div className="lg:pb-2">
          <h3 className="text-[28px] md:text-[34px] font-medium leading-[1.08] tracking-[-0.025em] text-zinc-950 text-balance">
            {BUDGET_APPROVAL_DEMO.contextTitle}
          </h3>
          <p className="mt-4 max-w-[48ch] text-[18px] md:text-[21px] leading-[1.45] tracking-[-0.015em] text-zinc-500">
            {BUDGET_APPROVAL_DEMO.contextBody}
          </p>
        </div>
      </div>
    </ScrollReveal>
  )
}

function BudgetStatsVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[13px] font-medium tracking-tight text-zinc-900">
          Food &amp; Dining
        </span>
        <span className="text-[11px] text-zinc-500 tracking-tight">Variable · CV 20%</span>
      </div>
      <dl className="mt-3.5 grid grid-cols-2 gap-x-5 gap-y-2.5">
        {BUDGET_STAT_ROWS.map((row) => (
          <div key={row.label} className="flex items-baseline justify-between gap-2">
            <dt className="text-[11px] text-zinc-400 tracking-tight">{row.label}</dt>
            <dd className="text-[12px] text-zinc-800 tabular-nums tracking-tight">{row.value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-4 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">{BUDGET_STATS_FOOTER}</span>
      </div>
    </AppWindow>
  )
}

function BudgetScenariosVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3">Two statistical scenarios</div>
      <ul className="space-y-3">
        {BUDGET_SCENARIOS.map((scenario) => (
          <li key={scenario.name} className="flex flex-col gap-0.5">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[13px] text-zinc-900 tracking-tight">{scenario.name}</span>
              <span className="flex items-baseline gap-1.5 tabular-nums tracking-tight">
                {scenario.delta ? (
                  <span className="text-[11px] text-emerald-600">{scenario.delta}</span>
                ) : null}
                <span className="text-[12px] text-zinc-900">{scenario.total}</span>
              </span>
            </div>
            <span className="text-[11px] text-zinc-500 leading-snug tracking-tight">
              {scenario.note}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3.5 pt-3 border-t border-zinc-100 flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span className="text-[11px] text-zinc-400 tracking-tight">Scope</span>
        {BUDGET_SCENARIO_SCOPES.map((scope) => (
          <span
            key={scope}
            className="text-[10px] text-zinc-600 bg-zinc-50 border border-zinc-200/70 rounded px-1.5 py-0.5 tracking-tight"
          >
            {scope}
          </span>
        ))}
      </div>
    </AppWindow>
  )
}

function BudgetPaceMiniStrip() {
  return (
    <div className="flex items-end gap-[2px]" aria-hidden>
      {Array.from({ length: BUDGET_PACE_TICKS }, (_, tick) => tick).map((tick) => {
        const isMarker = tick === BUDGET_PACE_MARKER
        const isCriticalOver = tick > BUDGET_PACE_MARKER && tick < BUDGET_PACE_FILLED
        const isFilled = tick < BUDGET_PACE_FILLED
        const color = isMarker
          ? '#f2b705'
          : isCriticalOver
            ? '#dc2626'
            : isFilled
              ? '#6dad95'
              : 'rgba(228,228,231,0.7)'
        return (
          <span
            key={`pace-tick-${tick}`}
            className="block w-[2px] rounded-full"
            style={{ height: 12, backgroundColor: color }}
          />
        )
      })}
    </div>
  )
}

function BudgetRiskVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3 mb-3">
        <span className="text-[12px] font-medium tracking-tight text-zinc-900">
          {BUDGET_RISK_DEMO.label}
        </span>
        <span className="text-[11px] text-zinc-400 tabular-nums tracking-tight">
          {BUDGET_RISK_DEMO.used}
        </span>
      </div>
      <BudgetPaceMiniStrip />
      <div className="mt-3.5 space-y-2">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-[11px] text-zinc-500 tracking-tight">
            {BUDGET_RISK_DEMO.paceLabel}
          </span>
          <span className="text-[12px] text-zinc-800 tabular-nums tracking-tight">
            {BUDGET_RISK_DEMO.paceValue}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-[11px] text-zinc-500 tracking-tight">
            {BUDGET_RISK_DEMO.runsOutLabel}
          </span>
          <span className="text-[12px] text-zinc-800 tabular-nums tracking-tight">
            {BUDGET_RISK_DEMO.runsOutValue}
          </span>
        </div>
      </div>
      <div className="mt-3.5 pt-3 border-t border-zinc-100 flex items-center gap-2">
        <span className="w-1.5 h-1.5 rounded-full bg-rose-500/90" />
        <span className="text-[11px] text-zinc-500 tracking-tight">{BUDGET_RISK_DEMO.footer}</span>
      </div>
    </AppWindow>
  )
}

export function BudgetSection() {
  return (
    <section id="budget" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Budgets you can actually keep."
          sub="Built from your own spending statistics, modeled as competing monthly caps, and paced against the month so the risk shows up early."
        />

        <div className="mt-12 flex flex-col gap-5">
          <FeatureBlock
            title="Budgets built with professional statistics."
            body="Vestry builds budget options from your own spending statistics — more than a simple average."
          >
            <ToolPermissionCard
              proposalGroup={DEMO_BUDGET_GROUP}
              messageId={4}
              canAct
              hideActions
              facts={DEMO_BUDGET_FACTS}
              verifiedClaims={DEMO_BUDGET_VERIFICATIONS}
              onApproveProposalGroup={noop}
              onApproveProposalGroupItem={noop}
              onRejectProposalGroup={noop}
              onRejectProposalGroupItem={noop}
              onEditProposalGroupItem={noop}
            />
          </FeatureBlock>

          <BudgetApprovalPaceCard />
        </div>

        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-5">
          <SmallTile
            title="Every target, defended by its own history."
            body="Each allocation carries six months of your spending — mean, percentiles and volatility — so no number is arbitrary, and the target sits where your own distribution puts it."
          >
            <BudgetStatsVignette />
          </SmallTile>
          <SmallTile
            delay={0.06}
            title="Competing statistical scenarios."
            body="From the same spending distribution, Vestry models alternate caps with a concrete basis for each scenario."
          >
            <BudgetScenariosVignette />
          </SmallTile>
          <SmallTile
            delay={0.12}
            title="It has seen this month before."
            body="Spending is paced live against the month, and run-out risk is scored against how the same month behaved across your history — so the warning comes early, not late."
          >
            <BudgetRiskVignette />
          </SmallTile>
        </div>
      </div>
    </section>
  )
}
