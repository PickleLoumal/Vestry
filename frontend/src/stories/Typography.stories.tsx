import '@fontsource-variable/shantell-sans/wght.css'
import '@fontsource/instrument-serif/400.css'

import type { Meta, StoryObj } from '@storybook/react-vite'
import type { ReactNode } from 'react'
import typographyAuditData from './generated/typography-audit.json'

type Specimen = {
  name: string
  source: string
  className: string
  sample: ReactNode
  surfaceClassName?: string
}

const coreApplicationSpecimens: Specimen[] = [
  {
    name: 'Workspace page title',
    source: 'settings and management pages',
    className: 'text-2xl font-medium tracking-[-0.03em] text-zinc-950',
    sample: 'Budgeting',
  },
  {
    name: 'Standalone page title',
    source: 'AutomationsPage',
    className: 'text-[28px] font-medium leading-tight tracking-[-0.035em] text-zinc-950',
    sample: 'Scheduled tasks',
  },
  {
    name: 'Workspace section heading',
    source: 'AccountsOverviewSection',
    className: 'text-lg font-semibold tracking-tight text-zinc-900 sm:text-xl',
    sample: 'Accounts overview',
  },
  {
    name: 'Panel heading',
    source: 'AccountActivityStatCard',
    className: 'text-[15px] font-semibold tracking-tight text-zinc-900',
    sample: 'Activity',
  },
  {
    name: 'Sidebar and breadcrumb item',
    source: 'SettingsLayout · AccountsWorkspaceHeader',
    className: 'text-[13px] font-medium tracking-[-0.01em] text-zinc-900',
    sample: 'Accounts / Everyday spending',
  },
  {
    name: 'Supporting copy',
    source: 'AutomationsPage',
    className: 'text-[14px] font-normal text-zinc-500',
    sample: 'Ask Vestry to schedule tasks, set reminders, or monitor for updates.',
  },
  {
    name: 'Property label',
    source: 'transaction and CSV review panels',
    className: 'text-[12px] font-medium text-zinc-500',
    sample: 'Transaction properties',
  },
  {
    name: 'Compact metadata',
    source: 'account, quant, and workflow cards',
    className: 'text-[11px] font-medium leading-4 text-zinc-500',
    sample: 'Gross through account · updated 2 minutes ago',
  },
]

const chatSpecimens: Specimen[] = [
  {
    name: 'Empty-chat greeting',
    source: 'ChatPage',
    className:
      'text-[20px] leading-[1.15] tracking-[-0.02em] text-zinc-900 md:text-[24px] [font-family:var(--font-family-sans)]',
    sample: 'What would you like to work through?',
  },
  {
    name: 'Chat surface text',
    source: 'ChatPage',
    className:
      'text-[15px] font-normal tracking-[-0.01em] text-zinc-900 [font-family:var(--font-family-sans)]',
    sample: 'Your cash position remains healthy across the current planning horizon.',
  },
  {
    name: 'Composer text',
    source: 'ChatComposer',
    className:
      'text-[14px] font-normal leading-[1.5] tracking-[-0.01em] text-zinc-900 [font-family:var(--font-family-sans)]',
    sample: 'Ask Vestry about your finances…',
  },
  {
    name: 'Answer h1',
    source: 'answerPresentation',
    className: 'text-[18px] font-medium tracking-tight text-zinc-950',
    sample: 'Recommended approach',
  },
  {
    name: 'Answer h2',
    source: 'answerPresentation',
    className: 'text-[15px] font-medium tracking-tight text-zinc-950',
    sample: 'What changes this month',
  },
  {
    name: 'Answer h3',
    source: 'answerPresentation',
    className: 'text-[13px] font-semibold tracking-tight text-zinc-950',
    sample: 'Monthly allocation',
  },
  {
    name: 'Answer h4',
    source: 'answerPresentation',
    className: 'text-[12px] font-semibold uppercase tracking-[0.06em] text-zinc-700',
    sample: 'Assumptions',
  },
  {
    name: 'Answer paragraph',
    source: 'answerPresentation',
    className: 'text-[14px] font-normal leading-7 text-zinc-900',
    sample:
      'Keep the emergency reserve intact and direct the remaining monthly surplus toward the highest-cost balance.',
  },
  {
    name: 'Answer list',
    source: 'answerPresentation',
    className: 'text-[14px] leading-7 text-zinc-900',
    sample: '1. Preserve the reserve · 2. Reduce expensive debt · 3. Review in 30 days',
  },
  {
    name: 'Answer link',
    source: 'answerPresentation',
    className:
      'font-medium text-zinc-900 underline decoration-zinc-300 underline-offset-4 hover:decoration-zinc-900',
    sample: 'Open the supporting source',
  },
  {
    name: 'Answer inline code',
    source: 'answerPresentation',
    className: 'rounded bg-zinc-100 px-1 py-0.5 font-mono text-[0.88em] text-zinc-800',
    sample: 'monthly_cash_flow',
  },
  {
    name: 'Answer code block',
    source: 'answerPresentation',
    className: 'rounded-xl bg-zinc-950 p-4 font-mono text-[12px] leading-5 text-zinc-100',
    sample: 'reserve_target = monthly_expenses * 6',
  },
  {
    name: 'Answer blockquote',
    source: 'answerPresentation',
    className: 'border-l border-zinc-300 pl-4 text-[14px] leading-7 text-zinc-700',
    sample: 'Maintain enough liquidity to avoid selling long-term assets under pressure.',
  },
  {
    name: 'Answer table header',
    source: 'answerPresentation',
    className: 'text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500',
    sample: 'Monthly impact',
  },
  {
    name: 'Answer table body',
    source: 'answerPresentation',
    className: 'text-[13px] leading-5 text-zinc-800',
    sample: 'Emergency reserve · HKD 150,000 · funded',
  },
  {
    name: 'Evidence value',
    source: 'AttributedAnswerRenderer',
    className:
      'tabular-nums text-zinc-950 underline decoration-1 decoration-dotted decoration-zinc-400 underline-offset-2',
    sample: 'HKD 248,320.42',
  },
  {
    name: 'Evidence citation marker',
    source: 'AttributedAnswerRenderer',
    className:
      'inline-flex size-4 items-center justify-center rounded-full bg-zinc-100 text-[10px] font-medium leading-none tabular-nums text-zinc-500',
    sample: '3',
  },
  {
    name: 'Evidence inspector value',
    source: 'DetailPropertyRow · AttributedAnswerRenderer',
    className: 'text-[13px] leading-[18px] tabular-nums text-zinc-700',
    sample: 'HKD 4,281.16',
  },
  {
    name: 'Evidence inspector metadata',
    source: 'AttributedAnswerRenderer',
    className: 'text-[11px] tabular-nums text-zinc-400',
    sample: '1 Jul 2026 – 22 Jul 2026',
  },
  {
    name: 'Evidence quote',
    source: 'AttributedAnswerRenderer',
    className: 'rounded-[10px] bg-zinc-50 px-3 py-2 text-[12px] leading-[18px] text-zinc-700',
    sample: 'The transaction was posted to the household operating account.',
  },
  {
    name: 'Formula disclosure',
    source: 'FormulaAccordion',
    className: 'text-[11px] text-zinc-400',
    sample: 'Calculation transparency (3)',
  },
  {
    name: 'Formula label',
    source: 'FormulaAccordion',
    className: 'text-[10px] tracking-tight text-zinc-400',
    sample: 'Monthly surplus',
  },
  {
    name: 'Formula expression',
    source: 'FormulaAccordion',
    className: 'text-[13px] text-zinc-700',
    sample: 'income − fixed costs − variable spending',
  },
  {
    name: 'Sources panel eyebrow',
    source: 'ChatSourcesBrowsePanel',
    className: 'text-[11px] font-medium uppercase tracking-wide text-zinc-400',
    sample: 'Sources (4)',
  },
  {
    name: 'Source result title',
    source: 'ChatSourcesBrowsePanel',
    className: 'text-[15px] font-medium text-zinc-900',
    sample: 'Household balance sheet methodology',
  },
  {
    name: 'Source URL',
    source: 'ChatSourcesBrowsePanel',
    className: 'font-mono text-[11px] text-zinc-400',
    sample: 'https://example.com/research/household-balance-sheet',
  },
]

const financialSpecimens: Specimen[] = [
  {
    name: 'Transaction amount input',
    source: 'AccountTransactionCreateForm',
    className:
      'text-[30px] font-light leading-none tabular-nums tracking-[-0.045em] text-zinc-950 [font-family:var(--font-family-sans)]',
    sample: '$12,480.00',
  },
  {
    name: 'Overview KPI · light',
    source: 'OverviewKpiRow · AccountsSummaryKpiRow',
    className: 'text-[28px] font-light leading-none tabular-nums tracking-tight text-zinc-900',
    sample: '$248,320.42',
  },
  {
    name: 'Overview KPI · semibold',
    source: 'AccountsOverviewSection · OverviewWalletCard',
    className: 'text-3xl font-semibold tabular-nums tracking-tight text-zinc-900',
    sample: '$248,320.42',
  },
  {
    name: 'Card metric',
    source: 'SpendingSummaryCard',
    className: 'text-xl font-light leading-none tabular-nums tracking-tight text-zinc-900',
    sample: '$4,281.16',
  },
  {
    name: 'Timeline date',
    source: 'StatementTimeline',
    className: 'text-[14px] font-normal tracking-tight tabular-nums text-zinc-900',
    sample: '22 Jul 2026',
  },
  {
    name: 'Dense financial row',
    source: 'BudgetScopeTable',
    className: 'text-[11px] tabular-nums text-zinc-700',
    sample: 'HKD 18,750.00 · 42.6%',
  },
]

const editorialSpecimens: Specimen[] = [
  {
    name: 'Editor h1',
    source: 'DreamMarkdownEditor · answerPresentation',
    className: 'vestry-type-title vestry-text-primary',
    sample: 'Financial life profile',
  },
  {
    name: 'Editor h2',
    source: 'DreamMarkdownEditor · answerPresentation',
    className: 'vestry-type-title vestry-text-primary',
    sample: 'Priorities and constraints',
  },
  {
    name: 'Editor h3',
    source: 'DreamMarkdownEditor · answerPresentation',
    className: 'vestry-type-title vestry-text-primary',
    sample: 'Near-term commitments',
  },
  {
    name: 'Editor paragraph',
    source: 'DreamMarkdownEditor · answerPresentation',
    className: 'vestry-type-normal vestry-text-primary',
    sample:
      'The household values flexibility while maintaining a durable reserve for education and relocation.',
  },
  {
    name: 'Inline code',
    source: 'DreamMarkdownEditor · answerPresentation',
    className: 'font-mono text-[13px] text-zinc-900',
    sample: 'reporting_currency',
  },
]

const specialistSpecimens: Specimen[] = [
  {
    name: 'Research display',
    source: 'ResearchPage',
    className: 'font-serif text-[44px] font-normal leading-[0.98] text-zinc-950 md:text-[64px]',
    sample: 'Multi-horizon household planning',
  },
  {
    name: 'Research body',
    source: 'ResearchPage',
    className: 'font-serif text-[18px] leading-[1.78] text-zinc-700 md:text-[19px]',
    sample:
      'A planning framework must preserve the timing, currency, and uncertainty of every future obligation.',
  },
  {
    name: 'Onboarding handwritten display',
    source: 'OnboardingWelcome',
    className:
      'text-[clamp(3.5rem,10vw,7.5rem)] font-normal leading-none tracking-normal text-zinc-950 [font-family:"Shantell_Sans_Variable","Bradley_Hand",cursive]',
    sample: 'Welcome',
  },
  {
    name: 'Public marketing display',
    source: 'landing primitives',
    className:
      'text-[34px] font-medium leading-[1.05] tracking-[-0.025em] text-zinc-900 md:text-[46px]',
    sample: 'A living financial system built around your decisions.',
  },
]

const observedSizes = [
  ['9px', 'dense metadata and utility UI'],
  ['10px', 'dense labels and compact technical UI'],
  ['11px', 'metadata · table headers · queue UI'],
  ['12px', 'property labels · compact technical data · compact controls'],
  ['13px', 'navigation · rows · compact headings · inline code'],
  ['14px', 'supporting copy · answer body · dates'],
  ['15px', 'chat surface · panel headings · detail titles'],
  ['16px', 'editor body · default content'],
  ['17–20px', 'secondary headings · dialog and chat titles'],
  ['22–24px', 'workspace titles · editor h1'],
  ['28–30px', 'standalone titles · financial KPIs and inputs'],
  ['34–76px+', 'marketing · research · onboarding display'],
] as const

const canonicalTypographyRoles = [
  {
    role: 'vestry-type-xs',
    intent: 'Microcopy, dense annotations and compact technical data',
    definition: '10px · 400 · 15px · tracking 0',
    contract: 'Use deliberately; component variants may own weight and line-height',
  },
  {
    role: 'vestry-type-small',
    intent: 'Muted metadata, table headers, compact controls and supporting labels',
    definition: '12px · 400 · 18px · tracking 0',
    contract: 'The supporting-information layer; not for primary content or account pills',
  },
  {
    role: 'vestry-type-normal',
    intent: 'Default application UI, labels, rows, controls and supporting text',
    definition: '14px · 400 · 1.5 (21px) · tracking 0',
    contract: 'The default for application pages',
  },
  {
    role: 'vestry-type-title',
    intent: 'Page, section and panel titles inside compact application pages',
    definition: '14px · 400 · 1.5 (21px) · tracking −0.01em',
    contract: 'Hierarchy comes from placement and spacing, not size or weight',
  },
  {
    role: 'vestry-type-display',
    intent: 'Standalone product prompts and high-emphasis non-financial statements',
    definition: '26px · 450 · 30px · tracking −0.02em',
    contract: 'Use sparingly; not a substitute for the 26px money role',
  },
  {
    role: 'vestry-type-money',
    intent: 'Primary financial summaries and KPI values',
    definition: '26px · 300 · 28px · tracking −0.02em',
    contract: 'Always use tabular numerals',
  },
  {
    role: 'vestry-numerals',
    intent: 'Dates, counts, percentages and financial figures inside application UI',
    definition: 'Inter Variable · lining tabular numerals',
    contract: 'Compose with a vestry-type-* role; code and mathematical notation are excluded',
  },
] as const

const canonicalTextTones = [
  {
    role: 'vestry-text-primary',
    value: '#18181b · zinc-900',
    intent: 'Primary content, titles and financial values',
  },
  {
    role: 'vestry-text-secondary',
    value: '#3f3f46 · zinc-700',
    intent: 'Supporting content and regular field labels',
  },
  {
    role: 'vestry-text-muted',
    value: '#71717a · zinc-500',
    intent: 'Metadata, table headings and lower-priority descriptions',
  },
  {
    role: 'vestry-text-subtle',
    value: '#a1a1aa · zinc-400',
    intent: 'De-emphasized hints, timestamps and secondary annotations',
  },
  {
    role: 'vestry-text-disabled',
    value: '#d4d4d8 · zinc-300',
    intent: 'Disabled, unavailable and placeholder states only',
  },
] as const

const componentTypographyExceptions = [
  {
    role: 'MoneyParts · internal',
    intent: 'Decimal fractions and currency inside MoneyParts',
    definition: '0.78em of its money context',
    contract: 'Component-owned; page typography must not override it',
  },
  {
    role: 'AccountPill · xs',
    intent: 'Canonical extra-small account identity component',
    definition: '10px · 500 · 13.33px',
    contract: 'Component-owned; descendants inherit from the pill',
  },
] as const

const auditCoverage = [
  ['TS/TSX utility literals', 'Included', 'Parsed with the TypeScript AST'],
  ['Global and component CSS', 'Included', 'Typography declarations are listed separately'],
  ['Electron splash HTML/CSS', 'Included', 'Desktop shell is a distinct audit scope'],
  ['Runtime computed styles', 'Not included', 'Requires browser-based visual regression'],
  ['Rendered frequency', 'Not included', 'Counts refer to source occurrences, not DOM instances'],
] as const

function StoryHeader({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string
  title: string
  description: string
}) {
  return (
    <header className="border-b border-zinc-200 pb-8">
      <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-400">{eyebrow}</p>
      <h1 className="mt-3 text-[32px] font-medium leading-tight tracking-[-0.04em] text-zinc-950">
        {title}
      </h1>
      <p className="mt-3 max-w-3xl text-[14px] leading-6 text-zinc-500">{description}</p>
    </header>
  )
}

function SectionIntro({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mb-5 mt-12 max-w-3xl">
      <h2 className="text-[18px] font-medium tracking-[-0.02em] text-zinc-950">{title}</h2>
      <div className="mt-2 text-[14px] leading-6 text-zinc-500">{children}</div>
    </div>
  )
}

function StatusPill({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex rounded-full border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-[11px] font-medium text-zinc-600">
      {children}
    </span>
  )
}

function CoverageTable() {
  return (
    <div className="overflow-hidden rounded-xl border border-zinc-200">
      {auditCoverage.map(([surface, status, note]) => (
        <div
          key={surface}
          className="grid gap-2 border-b border-zinc-100 px-5 py-4 last:border-0 md:grid-cols-[220px_120px_1fr] md:items-center"
        >
          <p className="text-[13px] font-medium text-zinc-900">{surface}</p>
          <div>
            <StatusPill>{status}</StatusPill>
          </div>
          <p className="text-[13px] leading-5 text-zinc-500">{note}</p>
        </div>
      ))}
    </div>
  )
}

function CanonicalRoleTable({
  roles = canonicalTypographyRoles,
}: {
  roles?: ReadonlyArray<{
    role: string
    intent: string
    definition: string
    contract: string
  }>
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200">
      <div className="min-w-[860px]">
        <div className="grid grid-cols-[180px_1fr_1fr_1.2fr] gap-5 border-b border-zinc-200 bg-zinc-50 px-5 py-3 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
          <span>Vestry name</span>
          <span>Intent</span>
          <span>Definition</span>
          <span>Contract</span>
        </div>
        {roles.map((role) => (
          <div
            key={role.role}
            className="grid grid-cols-[180px_1fr_1fr_1.2fr] gap-5 border-b border-zinc-100 px-5 py-4 last:border-0"
          >
            <code className="text-[12px] font-medium text-zinc-900">{role.role}</code>
            <p className="text-[13px] leading-5 text-zinc-600">{role.intent}</p>
            <p className="font-mono text-[11px] leading-5 text-zinc-500">{role.definition}</p>
            <p className="text-[13px] leading-5 text-zinc-500">{role.contract}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

function CanonicalTextToneTable() {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200">
      <div className="min-w-[720px]">
        <div className="grid grid-cols-[200px_220px_1fr] gap-5 border-b border-zinc-200 bg-zinc-50 px-5 py-3 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
          <span>Vestry name</span>
          <span>Value</span>
          <span>Intent</span>
        </div>
        {canonicalTextTones.map((tone) => (
          <div
            key={tone.role}
            className="grid grid-cols-[200px_220px_1fr] items-center gap-5 border-b border-zinc-100 px-5 py-4 last:border-0"
          >
            <code className="text-[12px] font-medium text-zinc-900">{tone.role}</code>
            <div className="flex items-center gap-3">
              <span
                aria-hidden="true"
                className={`size-5 rounded-full border border-black/5 ${tone.role}`}
                style={{ backgroundColor: 'currentColor' }}
              />
              <span className="font-mono text-[11px] text-zinc-500">{tone.value}</span>
            </div>
            <p className={`text-[13px] leading-5 ${tone.role}`}>{tone.intent}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

function SpecimenRow({ specimen }: { specimen: Specimen }) {
  return (
    <article className="grid gap-5 border-b border-zinc-100 py-6 last:border-0 md:grid-cols-[180px_minmax(0,1fr)_280px] md:items-center">
      <div>
        <h3 className="text-[12px] font-medium text-zinc-900">{specimen.name}</h3>
        <p className="mt-1 text-[11px] leading-4 text-zinc-400">{specimen.source}</p>
      </div>
      <div className={`min-w-0 rounded-lg px-4 py-5 ${specimen.surfaceClassName ?? 'bg-white'}`}>
        <div className={specimen.className}>{specimen.sample}</div>
      </div>
      <code className="block overflow-x-auto whitespace-pre-wrap break-words rounded-md bg-zinc-50 px-3 py-2 font-mono text-[10px] leading-4 text-zinc-500">
        {specimen.className}
      </code>
    </article>
  )
}

function SpecimenGroup({ title, specimens }: { title: string; specimens: Specimen[] }) {
  return (
    <section className="mt-12">
      <div className="mb-2 flex items-baseline justify-between gap-4">
        <h2 className="text-[17px] font-medium tracking-[-0.02em] text-zinc-950">{title}</h2>
        <span className="text-[11px] tabular-nums text-zinc-400">{specimens.length} styles</span>
      </div>
      <div className="border-t border-zinc-200">
        {specimens.map((specimen) => (
          <SpecimenRow key={`${specimen.source}-${specimen.name}`} specimen={specimen} />
        ))}
      </div>
    </section>
  )
}

function StoryFrame({ children }: { children: ReactNode }) {
  return (
    <main className="min-h-screen bg-white px-6 py-10 text-zinc-900 antialiased md:px-10 lg:px-14">
      <div className="mx-auto max-w-[1240px]">{children}</div>
    </main>
  )
}

function FamilyCard({
  name,
  stack,
  className,
  sample,
}: {
  name: string
  stack: string
  className: string
  sample: string
}) {
  return (
    <article className="min-w-0 border-t border-zinc-200 py-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[13px] font-medium text-zinc-900">{name}</h2>
        <code className="font-mono text-[10px] text-zinc-400">{stack}</code>
      </div>
      <p className={`mt-6 break-words text-[34px] leading-tight text-zinc-950 ${className}`}>
        {sample}
      </p>
      <p className={`mt-3 text-[15px] text-zinc-500 ${className}`}>
        ABCDEFGHIJKLMNOPQRSTUVWXYZ · abcdefghijklmnopqrstuvwxyz · 0123456789
      </p>
      <p className={`mt-2 text-[15px] text-zinc-500 ${className}`}>
        資產 負債 現金流 投資組合 · 资产 负债 现金流 投资组合
      </p>
    </article>
  )
}

type AuditScope =
  | 'Chat answer'
  | 'Chat chrome and activity'
  | 'Core application'
  | 'Specialist'
  | 'Global CSS'
  | 'Electron shell'

type TypographyUsage = {
  signature: string
  kind: 'utility' | 'css'
  count: number
  sources: Array<{ source: string; lines: number[] }>
  scope: AuditScope
}

const typographyUsages = typographyAuditData as TypographyUsage[]

function AuditSummary({ usages }: { usages: TypographyUsage[] }) {
  const occurrenceCount = usages.reduce((sum, usage) => sum + usage.count, 0)
  const sourceCount = new Set(
    usages.flatMap((usage) => usage.sources.map((source) => source.source))
  ).size
  return (
    <div className="mt-8 grid gap-px overflow-hidden rounded-xl border border-zinc-200 bg-zinc-200 sm:grid-cols-3">
      {[
        ['Unique recipes', usages.length],
        ['Literal occurrences', occurrenceCount],
        ['Source files', sourceCount],
      ].map(([label, value]) => (
        <div key={label} className="bg-white px-5 py-4">
          <p className="text-[11px] font-medium text-zinc-500">{label}</p>
          <p className="mt-2 text-[24px] font-light tabular-nums tracking-tight text-zinc-950">
            {value}
          </p>
        </div>
      ))}
    </div>
  )
}

function TypographySourceAudit({ scopes }: { scopes: AuditScope[] }) {
  const usages = typographyUsages.filter((usage) => scopes.includes(usage.scope))
  return (
    <>
      <AuditSummary usages={usages} />
      <div className="mt-8 border-t border-zinc-200">
        {usages.map((usage) => (
          <article
            key={`${usage.kind}-${usage.scope}-${usage.signature}`}
            className="grid gap-4 border-b border-zinc-100 py-5 lg:grid-cols-[minmax(240px,0.8fr)_minmax(320px,1.2fr)_90px]"
          >
            <div className="min-w-0">
              <p className="text-[11px] font-medium text-zinc-400">{usage.scope}</p>
              {usage.kind === 'utility' ? (
                <p className={`mt-2 break-words ${usage.signature}`}>
                  Vestry typography · HKD 248,320.42
                </p>
              ) : (
                <p className="mt-2 text-[13px] leading-5 text-zinc-600">
                  CSS or Electron shell declaration
                </p>
              )}
            </div>
            <div className="min-w-0">
              <code className="block whitespace-pre-wrap break-words rounded-md bg-zinc-50 px-3 py-2 font-mono text-[10px] leading-4 text-zinc-600">
                {usage.signature}
              </code>
              <details className="mt-2">
                <summary className="cursor-pointer text-[11px] text-zinc-400">
                  {usage.sources.length} source file{usage.sources.length === 1 ? '' : 's'}
                </summary>
                <ul className="mt-2 space-y-1 pl-4 font-mono text-[10px] leading-4 text-zinc-500">
                  {usage.sources.map((source) => (
                    <li key={source.source} className="break-all">
                      {source.source}:{source.lines.join(',')}
                    </li>
                  ))}
                </ul>
              </details>
            </div>
            <p className="text-right text-[11px] tabular-nums text-zinc-400">
              {usage.count} use{usage.count === 1 ? '' : 's'}
            </p>
          </article>
        ))}
      </div>
    </>
  )
}

const meta = {
  title: 'Foundations/Typography',
  parameters: {
    layout: 'fullscreen',
    controls: { disable: true },
  },
} satisfies Meta

export default meta

type Story = StoryObj<typeof meta>

export const Overview: Story = {
  name: '00 Overview',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Typography consolidation workspace"
        title="One place to review the Vestry type system"
        description="The existing font choices are preserved. This Storybook section separates observed production styles, consolidation candidates, intentional exceptions, and source coverage so decisions can be made before any production migration."
      />
      <SectionIntro title="How to use this section">
        Start with the font families and current size scale, review the semantic role proposal, then
        inspect Chat, financial, and specialist surfaces independently. Source audit pages are
        evidence indexes, not approved design tokens.
      </SectionIntro>
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {[
          ['Keep', 'Existing font families and intentional product character'],
          ['Consolidate', 'Near-duplicate recipes that appear to serve the same role'],
          ['Review', 'Small, low-contrast, or context-dependent styles'],
          ['Exception', 'Research, onboarding, and marketing languages'],
        ].map(([status, description]) => (
          <article key={status} className="rounded-xl border border-zinc-200 p-5">
            <StatusPill>{status}</StatusPill>
            <p className="mt-4 text-[14px] leading-6 text-zinc-600">{description}</p>
          </article>
        ))}
      </div>
      <SectionIntro title="Audit coverage">
        The generated index is refreshed before Storybook starts or builds. It now includes renderer
        utilities, CSS declarations, and the Electron splash surface without bundling raw source
        files.
      </SectionIntro>
      <CoverageTable />
    </StoryFrame>
  ),
}

export const FontFamilies: Story = {
  name: '01 Font families',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Loaded and locally declared families"
        title="Font family inventory"
        description="The primary renderer fonts plus deliberately distinct display contexts. CJK lines reveal where a local system fallback replaces the Latin family."
      />
      <div className="mt-10 grid gap-x-10 lg:grid-cols-2">
        <FamilyCard
          name="Application sans"
          stack="--font-family-sans"
          className="font-sans"
          sample="A calm view of every account"
        />
        <FamilyCard
          name="Technical mono"
          stack="--font-family-mono"
          className="font-mono tracking-tight"
          sample="ledger.account.current"
        />
        <FamilyCard
          name="Editorial serif"
          stack="--font-serif"
          className="font-serif"
          sample="Planning across generations"
        />
        <FamilyCard
          name="Onboarding handwritten"
          stack="Shantell Sans Variable"
          className='[font-family:"Shantell_Sans_Variable","Bradley_Hand",cursive]'
          sample="Welcome to Vestry"
        />
      </div>
    </StoryFrame>
  ),
}

export const ObservedSizeScale: Story = {
  name: '02 Observed size scale',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Audit aid"
        title="Observed size scale"
        description="This is a map of the current renderer, not a recommendation. Nearby sizes are intentionally left visible because they are the main candidates for consolidation."
      />
      <div className="mt-10 overflow-hidden border-y border-zinc-200">
        {observedSizes.map(([size, usage]) => (
          <div
            key={size}
            className="grid gap-2 border-b border-zinc-100 py-4 last:border-0 sm:grid-cols-[100px_1fr] sm:items-baseline"
          >
            <span className="font-mono text-[12px] text-zinc-900">{size}</span>
            <span className="text-[13px] text-zinc-500">{usage}</span>
          </div>
        ))}
      </div>
    </StoryFrame>
  ),
}

export const SemanticRoles: Story = {
  name: '03 Canonical typography',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Approved application system"
        title="Vestry canonical typography"
        description="The compact application contract approved from the Overview and Transactions pages. Page rules control the application voice; component-owned typography such as MoneyParts and account pills remains encapsulated."
      />
      <SectionIntro title="Canonical role map">
        Normal is the default application voice. XS is an explicit smaller tier, while titles and
        financial values add only the tracking or scale needed for their role.
      </SectionIntro>
      <CanonicalRoleTable />
      <SectionIntro title="Semantic text tones">
        Text tone is independent from type scale. Compose one vestry-type-* role with one
        vestry-text-* tone; do not encode a raw zinc value into a typography name.
      </SectionIntro>
      <CanonicalTextToneTable />
      <SectionIntro title="Component-owned exceptions">
        These treatments are intentionally not global utility classes. Their internal proportions
        belong to the component and remain protected from page typography.
      </SectionIntro>
      <CanonicalRoleTable roles={componentTypographyExceptions} />
    </StoryFrame>
  ),
}

export const CurrentInventory: Story = {
  name: '04 Current inventory',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Observed production styles"
        title="Current renderer inventory"
        description="A source-faithful specimen set. Repeated and conflicting styles remain separate so this page records the current state rather than pretending a token contract already exists."
      />
      <SpecimenGroup title="Core application" specimens={coreApplicationSpecimens} />
      <SpecimenGroup title="Chat and generated answers" specimens={chatSpecimens} />
      <SpecimenGroup title="Financial data" specimens={financialSpecimens} />
      <SpecimenGroup title="Editorial and structured content" specimens={editorialSpecimens} />
      <SpecimenGroup title="Specialist and outlier surfaces" specimens={specialistSpecimens} />
    </StoryFrame>
  ),
}

export const ChatSystem: Story = {
  name: '05 Chat system',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Chat chrome, answer document, evidence, formulas, and sources"
        title="Chat typography"
        description="A combined view of the Chat surface and the full visible answer contract. The shared answerPresentation contract is shown alongside evidence and supporting UI so hierarchy decisions are made in context."
      />
      <SpecimenGroup title="Chat chrome and composer" specimens={chatSpecimens.slice(0, 3)} />
      <SpecimenGroup title="Answer document" specimens={chatSpecimens.slice(3, 15)} />
      <SpecimenGroup title="Evidence, formulas, and sources" specimens={chatSpecimens.slice(15)} />
    </StoryFrame>
  ),
}

export const FinancialData: Story = {
  name: '06 Financial data',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Numbers, dates, percentages, and dense rows"
        title="Financial typography"
        description="Existing monetary and data treatments shown together. Tabular numerals are intentional; competing size and weight treatments remain visible for consolidation decisions."
      />
      <SpecimenGroup title="Financial values and rows" specimens={financialSpecimens} />
    </StoryFrame>
  ),
}

export const SpecialistSurfaces: Story = {
  name: '07 Specialist exceptions',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Intentional visual languages"
        title="Specialist typography exceptions"
        description="Research, onboarding, and public marketing styles are isolated here. They should be governed as named exceptions rather than forced into the core product scale."
      />
      <SpecimenGroup title="Specialist and outlier surfaces" specimens={specialistSpecimens} />
    </StoryFrame>
  ),
}

export const ChatSourceAudit: Story = {
  name: '90 Audit · Chat source',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Generated evidence index"
        title="Chat typography source audit"
        description="Detectable typography recipes in the answer renderer, transcript, composer, session chrome, thinking timeline, and source UI. Counts refer to source occurrences, not rendered DOM frequency."
      />
      <TypographySourceAudit scopes={['Chat answer', 'Chat chrome and activity']} />
    </StoryFrame>
  ),
}

export const CoreSourceAudit: Story = {
  name: '91 Audit · Core source',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Generated evidence index"
        title="Core application source audit"
        description="Detectable typography utility recipes outside Chat and specialist surfaces. This exposes one-off combinations that the curated specimen inventory intentionally groups together."
      />
      <TypographySourceAudit scopes={['Core application']} />
    </StoryFrame>
  ),
}

export const CompleteSourceAudit: Story = {
  name: '92 Audit · All sources',
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Generated evidence index"
        title="All detectable typography sources"
        description="The broadest static inventory: renderer utilities, global CSS, specialist surfaces, and Electron shell declarations. Tests, stories, generated files, and changelog fixture data are excluded; computed browser styles require separate visual regression."
      />
      <TypographySourceAudit
        scopes={[
          'Chat answer',
          'Chat chrome and activity',
          'Core application',
          'Specialist',
          'Global CSS',
          'Electron shell',
        ]}
      />
    </StoryFrame>
  ),
}
