import '@fontsource-variable/shantell-sans/wght.css'
import '@fontsource/instrument-serif/400.css'

import type { Meta, StoryObj } from '@storybook/react-vite'
import type { ReactNode } from 'react'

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
    name: 'Answer paragraph',
    source: 'answerPresentation',
    className: 'text-[14px] font-normal leading-7 text-zinc-900',
    sample:
      'Keep the emergency reserve intact and direct the remaining monthly surplus toward the highest-cost balance.',
  },
  {
    name: 'Answer table header',
    source: 'answerPresentation',
    className: 'text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500',
    sample: 'Monthly impact',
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
    source: 'DreamMarkdownEditor',
    className: 'text-[24px] font-semibold tracking-tight text-zinc-950',
    sample: 'Financial life profile',
  },
  {
    name: 'Editor h2',
    source: 'DreamMarkdownEditor',
    className: 'text-[20px] font-medium tracking-tight text-zinc-900',
    sample: 'Priorities and constraints',
  },
  {
    name: 'Editor h3',
    source: 'DreamMarkdownEditor',
    className: 'text-[16px] font-medium tracking-tight text-zinc-900',
    sample: 'Near-term commitments',
  },
  {
    name: 'Editor paragraph',
    source: 'DreamMarkdownEditor',
    className: 'text-[16px] font-normal leading-7 text-zinc-800',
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
    name: 'Bloomberg terminal label',
    source: 'BloombergShell',
    className:
      'bb-terminal-root text-[11px] font-semibold uppercase tracking-[0.12em] text-[#d8d4c7]',
    sample: 'VES ledger · private capital monitor',
    surfaceClassName: 'bg-[#11110f]',
  },
  {
    name: 'Bloomberg terminal data',
    source: 'BloombergShell',
    className: 'bb-terminal-root bb-mono text-[12px] tabular-nums text-[#d0a35a]',
    sample: 'HSI 25,538.07  +0.43%',
    surfaceClassName: 'bg-[#11110f]',
  },
  {
    name: 'Legacy paper display',
    source: 'layout/Header',
    className: 'text-5xl font-sans font-medium tracking-tight text-brown-900',
    sample: 'Vestry.',
    surfaceClassName: 'bg-paper-light',
  },
  {
    name: 'Legacy system label',
    source: 'layout/Header · OperationsBar',
    className: 'font-mono text-[10px] uppercase tracking-widest text-brown-800',
    sample: 'System operational · sys.ver.0.3.1',
    surfaceClassName: 'bg-paper-light',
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
  ['9px', 'legacy operations only'],
  ['10px', 'dense labels · legacy system UI'],
  ['11px', 'metadata · table headers · queue UI'],
  ['12px', 'property labels · terminal data · compact controls'],
  ['13px', 'navigation · rows · compact headings · inline code'],
  ['14px', 'supporting copy · answer body · dates'],
  ['15px', 'chat surface · panel headings · detail titles'],
  ['16px', 'editor body · default content'],
  ['17–20px', 'secondary headings · dialog and chat titles'],
  ['22–24px', 'workspace titles · editor h1'],
  ['28–30px', 'standalone titles · financial KPIs and inputs'],
  ['34–76px+', 'marketing · research · onboarding display'],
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

const meta = {
  title: 'Foundations/Typography audit',
  parameters: {
    layout: 'fullscreen',
    controls: { disable: true },
  },
} satisfies Meta

export default meta

type Story = StoryObj<typeof meta>

export const Inventory: Story = {
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Current state · not yet a token contract"
        title="Electron app typography inventory"
        description="A source-faithful view of the text recipes currently used across the Vestry renderer. Repeated and conflicting styles remain separate on purpose so this page can be used to decide the future global scale."
      />
      <SpecimenGroup title="Core application" specimens={coreApplicationSpecimens} />
      <SpecimenGroup title="Chat and generated answers" specimens={chatSpecimens} />
      <SpecimenGroup title="Financial data" specimens={financialSpecimens} />
      <SpecimenGroup title="Editorial and structured content" specimens={editorialSpecimens} />
      <SpecimenGroup title="Specialist and outlier surfaces" specimens={specialistSpecimens} />
    </StoryFrame>
  ),
}

export const FontFamilies: Story = {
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
        <FamilyCard
          name="Bloomberg terminal sans"
          stack="Arial, Helvetica Neue, Helvetica"
          className="bb-terminal-root"
          sample="Private capital monitor"
        />
        <FamilyCard
          name="Bloomberg terminal mono"
          stack="SF Mono, Menlo, Monaco, Consolas"
          className="bb-terminal-root bb-mono"
          sample="VES/TERM +0.43%"
        />
      </div>
    </StoryFrame>
  ),
}

export const ObservedSizeScale: Story = {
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

export const CoreApplicationOnly: Story = {
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Likely consolidation scope"
        title="Core application typography"
        description="The everyday Electron product surfaces, isolated from branded, editorial, onboarding, and terminal exceptions."
      />
      <SpecimenGroup title="Workspace and navigation" specimens={coreApplicationSpecimens} />
      <SpecimenGroup title="Chat and generated answers" specimens={chatSpecimens} />
      <SpecimenGroup title="Financial data" specimens={financialSpecimens} />
      <SpecimenGroup title="Editorial and structured content" specimens={editorialSpecimens} />
    </StoryFrame>
  ),
}

export const SpecialistSurfacesOnly: Story = {
  render: () => (
    <StoryFrame>
      <StoryHeader
        eyebrow="Possible intentional exceptions"
        title="Specialist typography"
        description="Distinct visual languages that should be reviewed independently before applying a global replacement."
      />
      <SpecimenGroup title="Specialist and outlier surfaces" specimens={specialistSpecimens} />
    </StoryFrame>
  ),
}
