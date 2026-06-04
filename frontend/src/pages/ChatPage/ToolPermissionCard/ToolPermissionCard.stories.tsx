import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Badge } from '@/components/ui/badge'
import { StructuredDocumentRenderer } from '@/components/widgets'
import { cn } from '@/lib/utils'
import type { AnalysisPart, FactRow, VerifiedClaim } from '@/shared/api/streaming'
import type { ProposalGroupView, ProposalItemView } from '../proposals/types'
import type { ToolPermissionState } from '../types'
import { BUDGET_ALLOCATION_COLOR_PALETTES } from './budgetPlan/BudgetAllocationSankey'
import {
  type BudgetPlanScope as BudgetPlanLegacyScope,
  budgetPlanScenarioTitle as budgetPlanLegacyScenarioTitle,
  renderBudgetPlanScenarioCard as renderBudgetPlanLegacyScenarioCard,
} from './budgetPlan/BudgetPlanLegacy.storybook'
import {
  PROPOSAL_FACTS,
  TOOL_PERMISSION_CATEGORIES,
  TOOL_PERMISSION_LOOKUP_DATA,
  buildBudgetPlanProposalGroup,
  buildInstallmentProposalGroup,
  buildInterleavedMixedProposalGroup,
  buildMixedProposalGroup,
  buildProposalGroup,
  buildSubscriptionChangeProposalGroup,
  buildSubscriptionRefChangeProposalGroup,
} from './fixtures'
import { ToolPermissionCard, ToolPermissionCardLookupDataProvider } from './index'
import { proposalStatusBadgeVariant, proposalStatusLabel } from './shared/statusLabels'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: Number.POSITIVE_INFINITY,
    },
  },
})

const noop = async () => undefined

const permission: ToolPermissionState = {
  callId: 'call_1',
  toolName: 'propose_transaction',
  arguments: { amount: 450, currency: 'CNY', description: 'Visa fee' },
  decision: 'ask',
  status: 'pending',
  reason: 'Needs approval',
  matchedRule: 'manual_review',
}

const readonlyTransactionGroup = buildProposalGroup(['固定支出'])
readonlyTransactionGroup.status = 'approved'
readonlyTransactionGroup.approved_at = '2026-04-13T00:10:00Z'
readonlyTransactionGroup.items = readonlyTransactionGroup.items.map((item) => ({
  ...item,
  status: 'approved',
}))

const budgetPlanAnalysisRows = [
  {
    category: '住房',
    mean: 18_000,
    p75: 18_000,
    p90: 18_000,
    analysis: '固定租金支出，均值与高分位完全重合；目标保留 18,000 HKD 是硬约束。',
  },
  {
    category: '餐饮',
    mean: 8420,
    p75: 9800,
    p90: 11_200,
    analysis: '高频且右尾温和；10,000 HKD 接近 P75，日常可执行，P90 差额交给 buffer。',
  },
  {
    category: '购物',
    mean: 2950,
    p75: 3600,
    p90: 5200,
    analysis: '非刚性但波动明显；目标低于 P75，适合作为主动压缩项而不是准备金项。',
  },
  {
    category: '身体',
    mean: 2760,
    p75: 3700,
    p90: 5800,
    analysis: '医疗与健康支出呈低频高额右尾；目标不能只看均值，至少需要独立 reserve。',
  },
  {
    category: '旅行',
    mean: 2100,
    p75: 2800,
    p90: 4400,
    analysis: '月度发生率不稳定；目标位于均值与 P75 之间，适合用本月计划校准。',
  },
  {
    category: 'App 订阅',
    mean: 1640,
    p75: 1900,
    p90: 2350,
    analysis: '订阅类自动扣款集中，波动较低；目标略低于 P75，但不能继续压缩。',
  },
  {
    category: '交通',
    mean: 1420,
    p75: 1750,
    p90: 2300,
    analysis: '通勤刚性中等；1,800 HKD 覆盖 P75，P90 差额主要来自临时打车。',
  },
  {
    category: '社交',
    mean: 980,
    p75: 1350,
    p90: 2100,
    analysis: '事件驱动型支出；目标高于均值但低于 P75，适合配合月份事件表控制。',
  },
  {
    category: '礼物',
    mean: 720,
    p75: 950,
    p90: 1800,
    analysis: '典型长尾分类；1,000 HKD 贴近 P75，P90 尾部不应直接写入固定额度。',
  },
]

const formatBudgetAnalysisHKD = (value: number) =>
  `${value.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} HKD`

const makeBudgetPlanAnalysisFact = ({
  id,
  label,
  displayValue,
  numericValue,
  fieldPath,
  calculationMethod,
  displayOrder,
  source = 'quant',
}: {
  id: string
  label: string
  displayValue: string
  numericValue: number
  fieldPath: string
  calculationMethod: string
  displayOrder: number
  source?: FactRow['source']
}): FactRow =>
  Object.assign(
    {
      id,
      label,
      source,
      kind: 'metric',
      unit: 'HKD',
      currency: 'HKD',
      group: 'budget-analysis-result',
      confidence: 0.96,
    },
    Object.fromEntries([
      ['display_value', displayValue],
      ['numeric_value', numericValue],
      ['query_timestamp', '2026-06-04T10:52:00+08:00'],
      ['tool_name', 'propose_budget_reallocation'],
      ['api_endpoint', '/agents/tools/propose_budget_reallocation'],
      ['field_path', fieldPath],
      ['calculation_method', calculationMethod],
      ['fact_scope', 'user_financial'],
      ['display_order', displayOrder],
    ])
  ) as FactRow

const budgetPlanAnalysisSummaryFacts: FactRow[] = [
  makeBudgetPlanAnalysisFact({
    id: 'budget-analysis-income-mean',
    label: '3 mo average income',
    displayValue: formatBudgetAnalysisHKD(50_000),
    numericValue: 50_000,
    fieldPath: 'summary.monthly_income_mean',
    calculationMethod: 'mean',
    displayOrder: -4,
  }),
  makeBudgetPlanAnalysisFact({
    id: 'budget-analysis-current-budget',
    label: 'Current budget',
    displayValue: formatBudgetAnalysisHKD(36_000),
    numericValue: 36_000,
    fieldPath: 'summary.current_budget',
    calculationMethod: 'current_budget',
    displayOrder: -3,
    source: 'calc',
  }),
  makeBudgetPlanAnalysisFact({
    id: 'budget-analysis-proposed-budget',
    label: 'Proposed budget',
    displayValue: formatBudgetAnalysisHKD(40_000),
    numericValue: 40_000,
    fieldPath: 'summary.proposed_budget',
    calculationMethod: 'sum_targets_plus_buffer',
    displayOrder: -2,
    source: 'calc',
  }),
  makeBudgetPlanAnalysisFact({
    id: 'budget-analysis-buffer',
    label: 'Category buffer',
    displayValue: formatBudgetAnalysisHKD(1200),
    numericValue: 1200,
    fieldPath: 'summary.category_buffer',
    calculationMethod: 'p90_tail_reserve',
    displayOrder: -1,
    source: 'calc',
  }),
]

const budgetPlanAnalysisFacts: FactRow[] = budgetPlanAnalysisRows.flatMap((row, index) => {
  const base = `budget-analysis-${index}`

  return [
    makeBudgetPlanAnalysisFact({
      id: `${base}-mean`,
      label: `${row.category} mean`,
      displayValue: formatBudgetAnalysisHKD(row.mean),
      numericValue: row.mean,
      fieldPath: `category_allocations.${row.category}.mean`,
      calculationMethod: 'mean',
      displayOrder: index * 3,
    }),
    makeBudgetPlanAnalysisFact({
      id: `${base}-p75`,
      label: `${row.category} P75`,
      displayValue: formatBudgetAnalysisHKD(row.p75),
      numericValue: row.p75,
      fieldPath: `category_allocations.${row.category}.p75`,
      calculationMethod: 'percentile:p75',
      displayOrder: index * 3 + 1,
    }),
    makeBudgetPlanAnalysisFact({
      id: `${base}-p90`,
      label: `${row.category} P90`,
      displayValue: formatBudgetAnalysisHKD(row.p90),
      numericValue: row.p90,
      fieldPath: `category_allocations.${row.category}.p90`,
      calculationMethod: 'percentile:p90',
      displayOrder: index * 3 + 2,
    }),
  ]
})

const budgetPlanAnalysisAllFacts = [...budgetPlanAnalysisSummaryFacts, ...budgetPlanAnalysisFacts]

const budgetPlanAnalysisVerifiedClaims: VerifiedClaim[] = budgetPlanAnalysisAllFacts.map(
  (fact) =>
    Object.assign(
      {
        label: fact.label,
        source: fact.source,
        confidence: 0.96,
        tooltip: `${fact.label}: ${fact.display_value}`,
      },
      Object.fromEntries([
        ['fact_id', fact.id],
        ['display_value', fact.display_value],
        ['numeric_value', fact.numeric_value],
        ['unit', fact.unit],
        ['match_type', 'exact'],
      ])
    ) as VerifiedClaim
)

const factToken = (id: string) => `{{FACT:${id}}}`

const budgetPlanAnalysisMarkdown = `Demo，我已经把这版预算方案按演示用的完整统计口径重新跑了一遍。

在制定科学的预算方案时，如果仅凭主观意图设定额度，往往会忽略刚性支出的硬约束（如身体医疗、长期订阅等），导致预算在月初执行时面临极大的赤字压力。根据我从您的账本记录中提取的历史完整月度统计诊断，您原先设定的紧缩方案在以下几个关键分类上，存在明显的统计学低估风险：

### 核心预算分类与历史统计对比

| 分类 | 历史月均支出 | P75（正常月份） | P90（尾部上限） | 统计学匹配度分析 |
| --- | --- | --- | --- | --- |
${budgetPlanAnalysisRows
  .map(
    (row, index) =>
      `| **${row.category}** | ${factToken(`budget-analysis-${index}-mean`)} | ${factToken(
        `budget-analysis-${index}-p75`
      )} | ${factToken(`budget-analysis-${index}-p90`)} | ${row.analysis} |`
  )
  .join('\n')}

---

### 刚性压力点定性剖析

1. **住房**：历史均值、P75、P90 都稳定在 ${factToken('budget-analysis-0-mean')}，说明这是完全刚性的月度约束；它不应该参与“压缩空间”的讨论。
2. **餐饮**：历史均值为 ${factToken('budget-analysis-1-mean')}，P75 为 ${factToken('budget-analysis-1-p75')}，P90 为 ${factToken('budget-analysis-1-p90')}。目标放在 P75 附近是合理的，既保留日常弹性，也不把尾部外食月份写成固定额度。
3. **身体与健康**：历史均值为 ${factToken('budget-analysis-3-mean')}，P90 已经到 ${factToken('budget-analysis-3-p90')}。这是低频高额右尾，不适合用均值硬压；更合理的做法是固定目标覆盖基础开销，再由 buffer 承接尾部。
4. **购物与社交**：购物 P90 为 ${factToken('budget-analysis-2-p90')}，社交 P90 为 ${factToken('budget-analysis-7-p90')}。这两类都是可控波动项，预算可以低于 P75，但必须承认执行上会牺牲部分非必要消费。`

const budgetPlanAnalysisParts: AnalysisPart[] = [
  {
    type: 'text',
    text: budgetPlanAnalysisMarkdown,
  },
]

const BudgetPlanAnalysisResultBlock = () => (
  <div className="min-h-screen bg-white">
    <div className="mx-auto max-w-6xl px-8 pt-12 pb-48 md:px-16">
      <div className="space-y-16 md:space-y-24">
        <div className="flex justify-end py-1">
          <div className="group flex min-w-0 max-w-4xl flex-col items-end gap-1">
            <div className="w-fit max-w-full rounded-2xl bg-zinc-50 px-4 py-3">
              <div className="text-left text-[16px] font-normal leading-relaxed whitespace-pre-wrap text-zinc-900">
                你考虑到我丰富的统计数据了吗
              </div>
            </div>
          </div>
        </div>

        <article className="max-w-6xl">
          <div className="my-4">
            <button
              type="button"
              aria-expanded="false"
              className="group flex cursor-pointer items-center gap-2 text-left transition-colors focus-visible:outline-none"
            >
              <span className="py-0 text-sm text-zinc-500 transition-colors group-hover:text-zinc-800">
                Thought for 44.7s
              </span>
            </button>
          </div>
          <div className="[&_table]:w-full [&_td:nth-child(1)]:w-[5.5rem] [&_td:nth-child(2)]:w-[9.5rem] [&_td:nth-child(2)]:whitespace-nowrap [&_td:nth-child(3)]:w-[9.5rem] [&_td:nth-child(3)]:whitespace-nowrap [&_td:nth-child(4)]:w-[9.5rem] [&_td:nth-child(4)]:whitespace-nowrap [&_td:nth-child(5)]:min-w-[24rem] [&_td:nth-child(5)]:whitespace-normal [&_th:nth-child(1)]:w-[5.5rem] [&_th:nth-child(2)]:w-[9.5rem] [&_th:nth-child(3)]:w-[9.5rem] [&_th:nth-child(4)]:w-[9.5rem] [&_th:nth-child(5)]:min-w-[24rem]">
            <StructuredDocumentRenderer
              parts={budgetPlanAnalysisParts}
              facts={budgetPlanAnalysisAllFacts}
              verifiedClaims={budgetPlanAnalysisVerifiedClaims}
            />
          </div>
        </article>
      </div>
    </div>
  </div>
)

const BudgetPlanLegacyStoryCard = ({
  proposalGroup,
  canAct,
  facts,
}: {
  proposalGroup: ProposalGroupView
  canAct: boolean
  facts: FactRow[]
}) => {
  const [pendingBudgetItemId, setPendingBudgetItemId] = useState<string | null>(null)
  const [budgetPlanScopes, setBudgetPlanScopes] = useState<Record<string, BudgetPlanLegacyScope>>(
    {}
  )
  const [activeBudgetItemId, setActiveBudgetItemId] = useState<string | null>(null)
  const items = useMemo(
    () => [...proposalGroup.items].sort((a, b) => a.display_order - b.display_order),
    [proposalGroup.items]
  )
  const activeBudgetItem =
    items.find((item) => item.item_id === activeBudgetItemId) ?? items[0] ?? null
  const inlineFactCtx = useMemo(
    () => ({
      factLookup: new Map(facts.map((fact) => [fact.id, fact])),
      claimLookup: new Map(),
    }),
    [facts]
  )
  const categoryLabelById = useMemo(
    () => new Map(TOOL_PERMISSION_CATEGORIES.map((category) => [category.id, category.name])),
    []
  )

  const approveScenario = async (item: ProposalItemView) => {
    const scope = budgetPlanScopes[item.item_id]
    if (scope !== 'this_month' && scope !== 'from_month') return

    setPendingBudgetItemId(item.item_id)
    setPendingBudgetItemId(null)
  }

  return (
    <Card className="overflow-hidden rounded-[18px] border-transparent bg-card shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_24px_rgba(0,0,0,0.04)]">
      <CardHeader className="flex flex-col gap-0 p-0">
        <div className="flex items-start justify-between gap-4 px-6 pb-5 pt-6">
          <div className="flex min-w-0 flex-col gap-1">
            <CardTitle className="text-balance text-lg font-semibold leading-snug tracking-tight text-foreground">
              Proposal
            </CardTitle>
          </div>
          <Badge
            variant={proposalStatusBadgeVariant(proposalGroup.status)}
            size="sm"
            className="shrink-0"
          >
            {proposalStatusLabel(proposalGroup.status)}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-0 p-0">
        <div className="overflow-x-auto px-6 pb-5">
          <div className="flex flex-col gap-4">
            {items.length > 1 ? (
              <div
                className="flex flex-wrap items-center gap-1.5"
                role="tablist"
                aria-label="Budget plan scenarios"
              >
                {items.map((item) => {
                  const active = item.item_id === activeBudgetItem?.item_id
                  return (
                    <button
                      key={item.item_id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      className={cn(
                        'h-7 rounded-md border px-2.5 text-[11px] transition-colors',
                        active
                          ? 'border-foreground bg-foreground text-background'
                          : 'border-border bg-background text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                      )}
                      onClick={() => setActiveBudgetItemId(item.item_id)}
                    >
                      {budgetPlanLegacyScenarioTitle(item)}
                    </button>
                  )
                })}
              </div>
            ) : null}
            <div className="relative pb-6">
              {items.length > 1 ? (
                <>
                  <div className="absolute inset-x-4 bottom-3 top-3 rounded-lg border border-border/25 bg-muted/30" />
                  <div className="absolute inset-x-8 bottom-0 top-6 rounded-lg border border-border/20 bg-muted/15" />
                </>
              ) : null}
              <div className="relative z-10 rounded-lg border border-border/55 bg-card px-4 shadow-[0_1px_2px_rgba(0,0,0,0.025)]">
                {activeBudgetItem
                  ? renderBudgetPlanLegacyScenarioCard(
                      activeBudgetItem,
                      budgetPlanScopes[activeBudgetItem.item_id] ?? '',
                      (scope) =>
                        setBudgetPlanScopes((current) => ({
                          ...current,
                          [activeBudgetItem.item_id]: scope,
                        })),
                      approveScenario,
                      pendingBudgetItemId,
                      canAct && proposalGroup.status === 'pending',
                      categoryLabelById,
                      inlineFactCtx
                    )
                  : null}
              </div>
            </div>
          </div>
        </div>
      </CardContent>
      <div className="flex flex-wrap items-center justify-end gap-1.5 bg-background px-6 pb-[22px] pt-2">
        <button
          type="button"
          className="h-7 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
        >
          Reject all
        </button>
      </div>
    </Card>
  )
}

const meta = {
  title: 'Chat/ToolPermissionCard',
  component: ToolPermissionCard,
  parameters: {
    layout: 'fullscreen',
  },
  decorators: [
    (Story, context) => {
      const isWideCanvas = context.id === 'chat-toolpermissioncard--budget-plan-analysis-result'

      return (
        <QueryClientProvider client={queryClient}>
          <ToolPermissionCardLookupDataProvider value={TOOL_PERMISSION_LOOKUP_DATA}>
            <div
              className={cn('min-h-screen', isWideCanvas ? 'bg-white' : 'bg-zinc-100 px-6 py-8')}
            >
              <div className={cn('mx-auto w-full', isWideCanvas ? 'max-w-none' : 'max-w-3xl')}>
                <Story />
              </div>
            </div>
          </ToolPermissionCardLookupDataProvider>
        </QueryClientProvider>
      )
    },
  ],
} satisfies Meta<typeof ToolPermissionCard>

export default meta

type Story = StoryObj<typeof meta>

export const AuthorizationRequest: Story = {
  args: {
    permission,
    onDecision: noop,
  },
}

export const TransactionMissingTag: Story = {
  args: {
    proposalGroup: buildProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const TransactionTagged: Story = {
  args: {
    proposalGroup: buildProposalGroup(['固定支出']),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const MixedTransactions: Story = {
  args: {
    proposalGroup: buildMixedProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const InterleavedMixedTransactions: Story = {
  args: {
    proposalGroup: buildInterleavedMixedProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const Installment: Story = {
  args: {
    proposalGroup: buildInstallmentProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const SubscriptionChanges: Story = {
  args: {
    proposalGroup: buildSubscriptionChangeProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const SubscriptionReferenceChange: Story = {
  args: {
    proposalGroup: buildSubscriptionRefChangeProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const BudgetPlan: Story = {
  argTypes: {
    budgetAllocationPalette: {
      control: 'select',
      options: Object.keys(BUDGET_ALLOCATION_COLOR_PALETTES),
    },
  },
  args: {
    proposalGroup: buildBudgetPlanProposalGroup(),
    messageId: 42,
    canAct: true,
    facts: PROPOSAL_FACTS,
    budgetAllocationPalette: 'earth',
    onApproveProposalGroup: noop,
    onApproveProposalGroupItem: noop,
    onRejectProposalGroup: noop,
    onRejectProposalGroupItem: noop,
    onEditProposalGroupItem: noop,
  },
}

export const BudgetPlanAnalysisResult: Story = {
  parameters: {
    layout: 'fullscreen',
  },
  render: () => <BudgetPlanAnalysisResultBlock />,
}

export const BudgetPlanLegacy: Story = {
  render: () => (
    <div className="relative left-1/2 w-[56rem] -translate-x-1/2">
      <BudgetPlanLegacyStoryCard
        proposalGroup={buildBudgetPlanProposalGroup()}
        canAct
        facts={PROPOSAL_FACTS}
      />
    </div>
  ),
}

export const ReadOnlyApproved: Story = {
  args: {
    proposalGroup: readonlyTransactionGroup,
    messageId: 42,
    canAct: false,
  },
}
