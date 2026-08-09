import { VestryLogo } from '@/components/brand/VestryLogo'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { Button } from '@/components/ui/Button'
import { MetricCard } from '@/components/ui/MetricCard'
import { VestryCard } from '@/components/ui/VestryCard'
import { cn } from '@/lib/utils'
import {
  CheckmarkCircle02Icon,
  CircleIcon,
  DashboardSpeed01Icon,
  Home03Icon,
  Layers01Icon,
  Target02Icon,
  TransactionIcon,
  WalletCardsIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { useEffect, useMemo, useRef, useState } from 'react'

type JourneyTaskId = 'activity' | 'insight' | 'budget' | 'goal' | 'automation'
type GuideStage = 'idle' | 'invite' | 'spotlight' | 'success'

type JourneyTask = {
  id: JourneyTaskId
  title: string
  description: string
}

const JOURNEY_TASKS: readonly JourneyTask[] = [
  {
    id: 'activity',
    title: 'Record your first activity',
    description: 'Add a real transaction to your ledger.',
  },
  {
    id: 'insight',
    title: 'Get your first financial readout',
    description: 'Ask Vestry to interpret your account data.',
  },
  {
    id: 'budget',
    title: 'Create your monthly budget',
    description: 'Give this month a clear spending boundary.',
  },
  {
    id: 'goal',
    title: 'Create your first goal',
    description: 'Turn your plan into a quantified target.',
  },
  {
    id: 'automation',
    title: 'Start a weekly review',
    description: 'Let Vestry keep the plan moving for you.',
  },
]

const NAV_ITEMS: readonly { label: string; icon: IconSvgElement; active?: boolean }[] = [
  { label: 'Overview', icon: Home03Icon },
  { label: 'Transactions', icon: TransactionIcon },
  { label: 'Accounts', icon: WalletCardsIcon },
  { label: 'Categories', icon: Layers01Icon },
  { label: 'Budgeting', icon: DashboardSpeed01Icon, active: true },
  { label: 'Goals', icon: Target02Icon },
  { label: 'Automations', icon: WorkflowCircle06Icon },
]

const INITIAL_COMPLETED_TASKS: readonly JourneyTaskId[] = ['activity', 'insight']

function ProgressSummary({ completed }: { completed: number }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex size-9 items-center justify-center rounded-full bg-zinc-50 text-[11px] font-medium tabular-nums text-zinc-700 shadow-[inset_0_0_0_1px_rgba(0,0,0,0.05)]">
        <InstallmentProgressRing current={completed} total={JOURNEY_TASKS.length} />
      </span>
      <div className="min-w-0">
        <h2 className="text-[15px] font-medium tracking-[-0.02em] text-zinc-950">
          Getting started
        </h2>
        <p className="mt-0.5 text-[12px] text-zinc-500">
          {completed} of {JOURNEY_TASKS.length} tasks completed
        </p>
      </div>
    </div>
  )
}

function TaskStatus({ complete }: { complete: boolean }) {
  return (
    <HugeiconsIcon
      icon={complete ? CheckmarkCircle02Icon : CircleIcon}
      size={16}
      strokeWidth={complete ? 1.8 : 1.5}
      className={complete ? 'text-zinc-500' : 'text-zinc-300'}
      aria-hidden
    />
  )
}

function ChecklistTaskRow({
  task,
  complete,
  current,
  next,
  separated,
  onSelect,
}: {
  task: JourneyTask
  complete: boolean
  current: boolean
  next: boolean
  separated: boolean
  onSelect?: () => void
}) {
  const actionable = current || next

  return (
    <button
      type="button"
      className={cn(
        'group flex w-full items-start gap-3 rounded-xl px-2 py-3 text-left outline-none transition-[background-color,box-shadow] focus-visible:ring-2 focus-visible:ring-zinc-300',
        actionable ? 'hover:bg-zinc-50' : 'cursor-default',
        separated && 'mt-2 border-t border-zinc-100 pt-5'
      )}
      onClick={onSelect}
      aria-current={current || next ? 'step' : undefined}
      disabled={!actionable || next}
    >
      <span className="mt-0.5 shrink-0">
        <TaskStatus complete={complete} />
      </span>
      <span className="min-w-0 flex-1">
        <span
          className={cn(
            'block text-[13px] font-medium leading-5 tracking-[-0.01em]',
            complete ? 'text-zinc-400 line-through' : 'text-zinc-900'
          )}
        >
          {task.title}
        </span>
        <span
          className={cn(
            'mt-0.5 block text-[12px] leading-[18px]',
            complete ? 'text-zinc-300' : 'text-zinc-500'
          )}
        >
          {task.description}
        </span>
      </span>
      {actionable ? (
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="mt-1 shrink-0 text-zinc-400 transition-[color,transform] group-hover:translate-x-0.5 group-hover:text-zinc-700"
          aria-hidden
        />
      ) : null}
    </button>
  )
}

function ChecklistPanel({
  completedTasks,
  onSelectBudget,
  onClose,
}: {
  completedTasks: ReadonlySet<JourneyTaskId>
  onSelectBudget: () => void
  onClose: () => void
}) {
  return (
    <VestryCard
      padding="md"
      className="absolute bottom-16 left-3 z-40 w-[398px] overflow-hidden shadow-[0_0_0_1px_rgba(0,0,0,0.035),0_18px_55px_-18px_rgba(0,0,0,0.28)]"
      aria-label="Getting started checklist"
      data-testid="getting-started-checklist"
    >
      <div className="flex items-start justify-between gap-4 border-b border-zinc-100 pb-4">
        <ProgressSummary completed={completedTasks.size} />
        <Button type="button" variant="ghost" size="xs" onClick={onClose}>
          Close
        </Button>
      </div>

      <div className="pt-2">
        {JOURNEY_TASKS.map((task, index) => {
          const complete = completedTasks.has(task.id)
          const isCurrent = task.id === 'budget' && !complete
          const isNext = task.id === 'goal' && completedTasks.has('budget')

          return (
            <ChecklistTaskRow
              key={task.id}
              task={task}
              complete={complete}
              current={isCurrent}
              next={isNext}
              separated={index === 3}
              onSelect={isCurrent ? onSelectBudget : undefined}
            />
          )
        })}
      </div>
    </VestryCard>
  )
}

function GuideMessage({
  eyebrow,
  title,
  children,
  actions,
  className,
  testId,
}: {
  eyebrow: string
  title: string
  children: React.ReactNode
  actions: React.ReactNode
  className?: string
  testId?: string
}) {
  return (
    <VestryCard
      padding="md"
      className={cn(
        'w-[340px] shadow-[0_0_0_1px_rgba(0,0,0,0.035),0_20px_60px_-20px_rgba(0,0,0,0.3)]',
        className
      )}
      aria-label="Vestry guide"
      data-testid={testId}
    >
      <div className="flex items-start gap-3">
        <VestryLogo className="mt-0.5 size-7 shrink-0" shape="rounded" variant="gray" />
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-medium text-zinc-400">{eyebrow}</p>
          <h3 className="mt-1 text-[14px] font-medium tracking-[-0.02em] text-zinc-950">{title}</h3>
          <div className="mt-1.5 text-[13px] leading-5 text-zinc-600">{children}</div>
          <div className="mt-4 flex items-center justify-end gap-2">{actions}</div>
        </div>
      </div>
    </VestryCard>
  )
}

function BudgetWorkspace({
  budgetCreated,
  spotlightActive,
  onCreateBudget,
}: {
  budgetCreated: boolean
  spotlightActive: boolean
  onCreateBudget: () => void
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col bg-[#fbfbfc]">
      <header className="flex h-[45px] shrink-0 items-center justify-between px-3">
        <div className="flex items-center gap-2 text-[13px] font-medium text-zinc-900">
          <HugeiconsIcon icon={DashboardSpeed01Icon} size={15} strokeWidth={1.7} aria-hidden />
          Budgeting
        </div>
        <span className="text-[12px] text-zinc-400">August 2026</span>
      </header>

      <main className="vestry-page-container flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto p-4">
        <div className="grid grid-cols-3 gap-3">
          <MetricCard layout="kpi" label="Monthly plan">
            <p className="text-[23px] font-normal tracking-[-0.035em] tabular-nums text-zinc-950">
              {budgetCreated ? 'HKD 31,800' : 'Not set'}
            </p>
            <p className="min-h-4 text-[11px] text-zinc-500">
              {budgetCreated ? 'Active for August' : 'Ready when you are'}
            </p>
          </MetricCard>
          <MetricCard layout="kpi" label="Spent">
            <p className="text-[23px] font-normal tracking-[-0.035em] tabular-nums text-zinc-950">
              HKD 12,460
            </p>
            <p className="min-h-4 text-[11px] text-zinc-500">Across 41 transactions</p>
          </MetricCard>
          <MetricCard layout="kpi" label="Remaining">
            <p className="text-[23px] font-normal tracking-[-0.035em] tabular-nums text-zinc-950">
              {budgetCreated ? 'HKD 19,340' : '—'}
            </p>
            <p className="min-h-4 text-[11px] text-zinc-500">
              {budgetCreated ? '61% of plan available' : 'Create a plan to track pace'}
            </p>
          </MetricCard>
        </div>

        <section className="grid min-h-[250px] grid-cols-[1.3fr_0.7fr] gap-4">
          <MetricCard
            as="section"
            padding="md"
            label="Monthly pace"
            headerEnd={<span className="text-[11px] text-zinc-400">18 days remaining</span>}
            className="min-h-[250px]"
            contentClassName="flex flex-col justify-between"
          >
            {budgetCreated ? (
              <>
                <div>
                  <p className="text-[13px] text-zinc-600">You are comfortably inside the plan.</p>
                  <div className="mt-8 h-2 overflow-hidden rounded-full bg-zinc-100">
                    <div className="h-full w-[39%] rounded-full bg-zinc-800" />
                  </div>
                  <div className="mt-2 flex justify-between text-[11px] tabular-nums text-zinc-400">
                    <span>HKD 12,460 spent</span>
                    <span>HKD 31,800 plan</span>
                  </div>
                </div>
                <p className="text-[12px] text-zinc-500">
                  Current pace leaves about HKD 1,074 per day.
                </p>
              </>
            ) : (
              <div className="flex h-full flex-col items-start justify-center py-6">
                <p className="text-[14px] font-medium tracking-[-0.02em] text-zinc-900">
                  Give this month a boundary
                </p>
                <p className="mt-1 max-w-md text-[13px] leading-5 text-zinc-500">
                  Vestry can compare your live spending with one monthly total and help refine it
                  over time.
                </p>
                <Button
                  type="button"
                  size="sm"
                  className={cn(
                    'mt-5',
                    spotlightActive &&
                      'relative z-30 shadow-[0_0_0_4px_rgba(255,255,255,0.95),0_0_0_7px_rgba(39,39,42,0.4)]'
                  )}
                  onClick={onCreateBudget}
                  data-testid="set-monthly-budget"
                >
                  Set monthly budget
                </Button>
              </div>
            )}
          </MetricCard>

          <MetricCard as="section" padding="md" label="Category shape" className="min-h-[250px]">
            <div className="space-y-4 pt-2">
              {[
                ['Housing', 'HKD 8,900', '72%'],
                ['Food', 'HKD 2,480', '47%'],
                ['Transport', 'HKD 1,080', '35%'],
                ['Lifestyle', 'HKD 0', '0%'],
              ].map(([label, amount, width]) => (
                <div key={label}>
                  <div className="flex items-center justify-between gap-3 text-[12px]">
                    <span className="text-zinc-600">{label}</span>
                    <span className="tabular-nums text-zinc-400">{amount}</span>
                  </div>
                  <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-zinc-100">
                    <div className="h-full rounded-full bg-zinc-300" style={{ width }} />
                  </div>
                </div>
              ))}
            </div>
          </MetricCard>
        </section>
      </main>
    </div>
  )
}

export function GettingStartedChecklistDemo() {
  const [completedTasks, setCompletedTasks] = useState<ReadonlySet<JourneyTaskId>>(
    () => new Set(INITIAL_COMPLETED_TASKS)
  )
  const [panelOpen, setPanelOpen] = useState(true)
  const [guideStage, setGuideStage] = useState<GuideStage>('idle')
  const showMeButtonRef = useRef<HTMLButtonElement>(null)
  const budgetCreated = completedTasks.has('budget')
  const completionLabel = `${completedTasks.size} of ${JOURNEY_TASKS.length} complete`

  const nextTaskLabel = useMemo(() => {
    if (!budgetCreated) return 'Create your monthly budget'
    return 'Create your first goal'
  }, [budgetCreated])

  useEffect(() => {
    if (guideStage === 'invite') showMeButtonRef.current?.focus()
  }, [guideStage])

  useEffect(() => {
    if (guideStage === 'idle') return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      setGuideStage('idle')
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [guideStage])

  function openBudgetGuide() {
    setPanelOpen(false)
    setGuideStage('invite')
  }

  function completeBudgetTask() {
    if (budgetCreated) return
    setCompletedTasks((current) => new Set([...current, 'budget']))
    setGuideStage('success')
  }

  function resetDemo() {
    setCompletedTasks(new Set(INITIAL_COMPLETED_TASKS))
    setPanelOpen(true)
    setGuideStage('idle')
  }

  return (
    <div className="min-h-screen overflow-auto bg-zinc-100 p-6 text-zinc-950">
      <div className="mx-auto flex min-h-[720px] min-w-[1040px] max-w-[1280px] overflow-hidden rounded-[20px] bg-white shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_24px_70px_-28px_rgba(0,0,0,0.35)]">
        <aside className="relative flex w-[172px] shrink-0 flex-col border-r border-zinc-200/70 bg-[#f4f4f5] px-2 pb-3 pt-4">
          <div className="flex h-8 items-center gap-2 px-2">
            <VestryLogo className="size-6" shape="rounded" />
            <span className="text-[13px] font-medium tracking-[-0.02em] text-zinc-900">Vestry</span>
          </div>

          <nav className="mt-5 flex flex-col gap-0.5" aria-label="Demo navigation">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.label}
                type="button"
                className={cn(
                  'flex h-8 items-center gap-2 rounded-lg px-2 text-[12px] outline-none transition-[background-color,color] focus-visible:ring-2 focus-visible:ring-zinc-300',
                  item.active
                    ? 'bg-white text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.04),0_1px_2px_rgba(0,0,0,0.03)]'
                    : 'text-zinc-500 hover:bg-black/[0.035] hover:text-zinc-800'
                )}
              >
                <HugeiconsIcon icon={item.icon} size={15} strokeWidth={1.7} aria-hidden />
                {item.label}
              </button>
            ))}
          </nav>

          <div className="mt-auto flex items-center justify-between gap-2 px-1">
            <button
              type="button"
              className={cn(
                'flex h-9 min-w-0 flex-1 items-center gap-2 rounded-xl px-2 text-left outline-none transition-[background-color,box-shadow] hover:bg-black/[0.04] focus-visible:ring-2 focus-visible:ring-zinc-300',
                panelOpen && 'bg-white shadow-[0_0_0_1px_rgba(0,0,0,0.05)]'
              )}
              onClick={() => setPanelOpen((open) => !open)}
              aria-expanded={panelOpen}
              aria-label={`Open getting started checklist, ${completionLabel}`}
            >
              <InstallmentProgressRing current={completedTasks.size} total={JOURNEY_TASKS.length} />
              <span className="min-w-0 truncate text-[11px] font-medium text-zinc-700">
                {nextTaskLabel}
              </span>
            </button>
          </div>
        </aside>

        <div className="relative isolate flex min-w-0 flex-1">
          <BudgetWorkspace
            budgetCreated={budgetCreated}
            spotlightActive={guideStage === 'spotlight'}
            onCreateBudget={completeBudgetTask}
          />

          <Button
            type="button"
            variant="ghost"
            size="xs"
            className="absolute right-4 top-2 z-10"
            onClick={resetDemo}
          >
            Reset demo
          </Button>

          {guideStage === 'spotlight' ? (
            <div className="absolute inset-0 z-20 bg-black/30 backdrop-blur-[1px]" aria-hidden />
          ) : null}

          {guideStage === 'invite' ? (
            <GuideMessage
              eyebrow="Vestry guide · about 30 seconds"
              title="Build your first monthly plan"
              testId="guide-invite"
              className="absolute bottom-5 right-5 z-40"
              actions={
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setGuideStage('idle')}
                  >
                    Skip guide
                  </Button>
                  <Button
                    ref={showMeButtonRef}
                    type="button"
                    size="sm"
                    onClick={() => setGuideStage('spotlight')}
                  >
                    Show me
                  </Button>
                </>
              }
            >
              I’ll point out where to set the total. You stay in control of the real value.
            </GuideMessage>
          ) : null}

          {guideStage === 'spotlight' ? (
            <GuideMessage
              eyebrow="Step 1 of 1"
              title="Start with one monthly boundary"
              testId="spotlight-message"
              className="absolute bottom-[150px] left-[54px] z-40"
              actions={
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setGuideStage('idle')}
                >
                  Skip guide
                </Button>
              }
            >
              Select <span className="font-medium text-zinc-900">Set monthly budget</span>. Vestry
              will use your existing income and spending as the starting point.
            </GuideMessage>
          ) : null}

          {guideStage === 'success' ? (
            <GuideMessage
              eyebrow="Task completed · 3 of 5"
              title="Your August plan is active"
              testId="guide-success"
              className="absolute bottom-5 right-5 z-40"
              actions={
                <Button
                  type="button"
                  size="sm"
                  onClick={() => {
                    setGuideStage('idle')
                    setPanelOpen(true)
                  }}
                >
                  Continue to goals
                  <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
                </Button>
              }
            >
              Vestry can now compare live spending with your plan. Next, give that surplus a job.
            </GuideMessage>
          ) : null}

          {panelOpen ? (
            <ChecklistPanel
              completedTasks={completedTasks}
              onSelectBudget={openBudgetGuide}
              onClose={() => setPanelOpen(false)}
            />
          ) : null}

          <p className="sr-only" aria-live="polite">
            {guideStage === 'success' ? 'Monthly budget task completed.' : completionLabel}
          </p>
        </div>
      </div>
    </div>
  )
}
