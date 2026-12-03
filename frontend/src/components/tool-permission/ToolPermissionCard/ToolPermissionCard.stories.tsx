import type { ChatFileAttachment, ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useEffect, useState } from 'react'

import {
  VESTRY_DECISION_VISIBLE_MS,
  type VestryDecisionOutcome,
  VestryDecisionPill,
} from '@/components/ui/VestryDecisionBar'
import { AttributedAnswerRenderer } from '@/components/widgets'
import { cn } from '@/lib/utils'
import { ChatInput } from '@/pages/ChatPage/ChatInput'
import type {
  AnswerBlock,
  AnswerDocument,
  AttributionGraphSnapshot,
  EvidenceItem,
  InlineNode,
} from '@vestry/runtime-contracts'
import type { ProposalGroupView } from '../proposals/types'
import type { ToolPermissionState } from '../types'
import { BUDGET_ALLOCATION_COLOR_PALETTES } from './budgetPlan/BudgetAllocationSankey'
import {
  TOOL_PERMISSION_LOOKUP_DATA,
  buildAccountReconciliationProposalGroup,
  buildBudgetPlanProposalGroup,
  buildGoalDefinitionProposalGroup,
  buildInstallmentProposalGroup,
  buildInterleavedMixedProposalGroup,
  buildMixedProposalGroup,
  buildProposalGroup,
  buildSubscriptionChangeProposalGroup,
  buildSubscriptionRefChangeProposalGroup,
} from './fixtures'
import { ToolPermissionCard, ToolPermissionCardLookupDataProvider } from './index'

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

const dreamProfilePermission: ToolPermissionState = {
  callId: 'call_dream_profile',
  toolName: 'dream_profile_commit',
  arguments: {
    base_revision_id: 'e0dca3b7-188e-4920-843c-6c284a70d9a1',
    evidence_refs: ['financial_position.savings_rate_percent'],
    operations: [{ op: 'replace', path: '/financial_position' }],
    snapshot_id: '8996bbdcf49ebc35069aba5028f282dfb82863b8e9006d47701b0cbfc6ea7d30',
  },
  decision: 'ask',
  status: 'pending',
  reason: 'This tool can modify state and requires approval before execution.',
  matchedRule: 'mutating-tool',
}

const memoryPermission: ToolPermissionState = {
  callId: 'call_memory_permission',
  toolName: 'remember',
  arguments: {
    memory_type: 'financial_state',
    title: 'Personal financial preference',
    body: 'Keep this preference available for future financial guidance.',
  },
  decision: 'ask',
  status: 'pending',
  reason: 'Memory updates require your approval.',
  matchedRule: 'memory-write-confirmation',
}

const automationPermission: ToolPermissionState = {
  callId: 'call_automation_permission',
  toolName: 'automation_manage',
  arguments: {
    action: 'create',
    name: 'Monthly spending review',
    instruction: 'Review monthly spending and surface material changes.',
  },
  decision: 'ask',
  status: 'pending',
  reason: 'Automation changes require your approval.',
  matchedRule: 'automation-write-confirmation',
}

const readonlyTransactionGroup = buildProposalGroup(['固定支出'])
readonlyTransactionGroup.status = 'approved'
readonlyTransactionGroup.approved_at = '2026-04-13T00:10:00Z'
readonlyTransactionGroup.items = readonlyTransactionGroup.items.map((item) => ({
  ...item,
  status: 'approved',
}))

const readonlySubscriptionGroup = buildSubscriptionChangeProposalGroup()
readonlySubscriptionGroup.status = 'approved'
readonlySubscriptionGroup.approved_at = '2026-07-21T04:00:00Z'
readonlySubscriptionGroup.items = readonlySubscriptionGroup.items.map((item) => ({
  ...item,
  status: 'approved',
}))

const proposalGallery = [
  ['Transaction · missing tag', buildProposalGroup()],
  ['Transaction · tagged', buildProposalGroup(['固定支出'])],
  ['Transaction · mixed currencies', buildMixedProposalGroup()],
  ['Transaction · interleaved', buildInterleavedMixedProposalGroup()],
  ['Installment', buildInstallmentProposalGroup()],
  ['Account reconciliation', buildAccountReconciliationProposalGroup()],
  ['Goal definition', buildGoalDefinitionProposalGroup()],
  ['Subscription changes', buildSubscriptionChangeProposalGroup()],
  ['Subscription reference change', buildSubscriptionRefChangeProposalGroup()],
  ['Budget plan', buildBudgetPlanProposalGroup()],
  ['Approved transaction', readonlyTransactionGroup],
  ['Approved subscription', readonlySubscriptionGroup],
] as const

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

const BUDGET_ANALYSIS_DOCUMENT_ID = 'budget-analysis-document'
const BUDGET_ANALYSIS_RUN_ID = 'budget-analysis-run'
const BUDGET_ANALYSIS_SESSION_ID = 'budget-analysis-session'
const BUDGET_ANALYSIS_SOURCE_ID = 'budget-history-source'
const BUDGET_ANALYSIS_SOURCE_REVISION = 'ledger-revision-2026-06-04'

const storyHash = (seed: string): string => {
  let value = 2_166_136_261
  for (const character of seed) {
    value ^= character.codePointAt(0) ?? 0
    value = Math.imul(value, 16_777_619)
  }
  return (value >>> 0).toString(16).padStart(8, '0').repeat(8)
}

const budgetPlanMetricDefinitions = [
  { key: 'mean', label: 'mean', calculationMethod: 'mean' },
  { key: 'p75', label: 'P75', calculationMethod: 'percentile:p75' },
  { key: 'p90', label: 'P90', calculationMethod: 'percentile:p90' },
] as const

const budgetPlanAnalysisEvidence: EvidenceItem[] = budgetPlanAnalysisRows.flatMap((row, index) =>
  budgetPlanMetricDefinitions.map((metric) => {
    const evidenceId = `budget-analysis-${index}-${metric.key}`
    const spanId = `${evidenceId}-source-span`
    const locator = `category_allocations.${row.category}.${metric.key}`
    const numericValue = row[metric.key]

    return {
      evidence_id: evidenceId,
      origin_run_id: BUDGET_ANALYSIS_RUN_ID,
      origin_call_id: 'budget-analysis-call',
      tool_name: 'propose_budget_reallocation',
      source: 'ledger',
      kind: 'fact',
      label: `${row.category} ${metric.label}`,
      display_value: formatBudgetAnalysisHKD(numericValue),
      quantity: {
        decimal_value: numericValue.toString(),
        dimension: 'currency',
        canonical_unit: 'HKD',
        currency: 'HKD',
        per_unit: null,
        measure: 'spending',
        entity_scope: row.category,
        temporal_scope: 'historical-complete-months',
        aggregation: metric.key,
        scenario_id: 'budget-reallocation-demo',
      },
      source_revision: BUDGET_ANALYSIS_SOURCE_REVISION,
      locator,
      captured_at: '2026-06-04T10:52:00+08:00',
      confidence: 0.96,
      source_span_ids: [spanId],
      metadata: {
        calculation_method: metric.calculationMethod,
        fact_scope: 'user_financial',
      },
    }
  })
)

const budgetPlanAnalysisEvidenceById = new Map(
  budgetPlanAnalysisEvidence.map((evidence) => [evidence.evidence_id, evidence])
)

const budgetPlanAnalysisClaims: AttributionGraphSnapshot['claims'] = []
const budgetPlanAnalysisAnswerSpans: AttributionGraphSnapshot['answer_spans'] = []
const budgetPlanAnalysisEdges: AttributionGraphSnapshot['edges'] = []
const budgetPlanAnalysisAssessments: AttributionGraphSnapshot['assessments'] = []

type BudgetTextMark = 'strong' | 'emphasis' | 'code' | 'strikethrough'
type BudgetClaimSegment =
  | { type: 'text'; text: string; marks?: BudgetTextMark[] }
  | { type: 'evidence'; evidenceId: string; marks?: BudgetTextMark[] }

const budgetText = (nodeId: string, text: string, marks: BudgetTextMark[] = []): InlineNode => ({
  type: 'text',
  node_id: nodeId,
  marks,
  text,
})

const buildBudgetClaimInlines = ({
  blockId,
  containerId = blockId,
  claimKey,
  claimType,
  verifiability,
  entityScope,
  segments,
}: {
  blockId: string
  containerId?: string
  claimKey: string
  claimType: AttributionGraphSnapshot['claims'][number]['claim_type']
  verifiability: AttributionGraphSnapshot['claims'][number]['verifiability']
  entityScope: string | null
  segments: BudgetClaimSegment[]
}): InlineNode[] => {
  const claimId = `${claimKey}-claim`
  const answerSpanId = `${claimKey}-answer-span`
  const edgeId = `${claimKey}-edge`
  const mentionIdsByEvidence = new Map<string, string[]>()

  const inlines = segments.map((segment, index): InlineNode => {
    const nodeId = `${claimKey}-node-${index}`
    if (segment.type === 'text') return budgetText(nodeId, segment.text, segment.marks)

    const evidence = budgetPlanAnalysisEvidenceById.get(segment.evidenceId)
    if (!evidence) throw new Error(`Missing budget analysis evidence: ${segment.evidenceId}`)
    const mentionId = `${claimKey}-mention-${index}`
    mentionIdsByEvidence.set(segment.evidenceId, [
      ...(mentionIdsByEvidence.get(segment.evidenceId) ?? []),
      mentionId,
    ])
    return {
      type: 'evidence_value',
      node_id: nodeId,
      marks: segment.marks ?? [],
      mention_id: mentionId,
      evidence_id: segment.evidenceId,
      claim_id: claimId,
      edge_id: edgeId,
    }
  })

  const inlineText = (inline: InlineNode): string => {
    if (inline.type === 'text') return inline.text
    if (inline.type === 'evidence_value')
      return budgetPlanAnalysisEvidenceById.get(inline.evidence_id)?.display_value ?? ''
    return ''
  }
  const claimText = inlines.map(inlineText).join('')
  const firstInline = inlines[0]
  const lastInline = inlines.at(-1)
  if (!firstInline || !lastInline) throw new Error(`Budget claim ${claimKey} has no content`)

  budgetPlanAnalysisClaims.push({
    claim_id: claimId,
    ordinal: budgetPlanAnalysisClaims.length,
    claim_text: claimText,
    answer_span_id: answerSpanId,
    claim_type: claimType,
    verifiability,
    entity_scope: entityScope,
    temporal_scope: 'historical-complete-months',
    polarity: 'positive',
  })
  budgetPlanAnalysisAnswerSpans.push({
    span_id: answerSpanId,
    claim_id: claimId,
    start: {
      block_id: blockId,
      container_id: containerId,
      leaf_id: firstInline.node_id,
      utf8_offset: 0,
      affinity: 'before',
    },
    end: {
      block_id: blockId,
      container_id: containerId,
      leaf_id: lastInline.node_id,
      utf8_offset: new TextEncoder().encode(inlineText(lastInline)).length,
      affinity: 'after',
    },
    quote: claimText,
    quote_hash: storyHash(`claim:${claimText}`),
  })

  const bindings = [...mentionIdsByEvidence.entries()].map(([evidenceId, mentionIds]) => {
    const evidence = budgetPlanAnalysisEvidenceById.get(evidenceId)
    if (!evidence) throw new Error(`Missing budget analysis evidence: ${evidenceId}`)
    return {
      evidence_id: evidenceId,
      value_mention_ids: mentionIds,
      evidence_span_ids: evidence.source_span_ids,
      role: 'premise' as const,
      necessity: 'necessary' as const,
    }
  })

  if (verifiability === 'verifiable') {
    if (bindings.length === 0)
      throw new Error(`Verifiable budget claim ${claimKey} has no evidence`)
    budgetPlanAnalysisEdges.push({
      edge_id: edgeId,
      claim_id: claimId,
      relation: 'supports',
      support_mode: bindings.length > 1 ? 'joint' : 'direct',
      bindings,
      formula_id: null,
      confidence: 0.96,
      evaluator: 'storybook-deterministic-attribution',
      explanation:
        'Directly supported by the historical budget distribution evidence shown inline.',
    })
  }
  budgetPlanAnalysisAssessments.push({
    assessment_id: `${claimKey}-assessment`,
    claim_id: claimId,
    status: verifiability === 'verifiable' ? 'verified_direct' : 'interpretive',
    edge_ids: verifiability === 'verifiable' ? [edgeId] : [],
    confidence: verifiability === 'verifiable' ? 0.96 : 0.86,
    reason_codes: [
      verifiability === 'verifiable' ? 'structured_ledger_evidence' : 'budget_interpretation',
    ],
    authoritative: true,
  })

  return inlines
}

const budgetPlanTableBlockId = 'budget-analysis-table'
const budgetPlanAnalysisBlocks: AnswerBlock[] = [
  {
    type: 'paragraph',
    block_id: 'budget-analysis-intro',
    inlines: [
      budgetText(
        'budget-analysis-intro-text',
        'Demo，我已经把这版预算方案按演示用的完整统计口径重新跑了一遍。'
      ),
    ],
  },
  {
    type: 'paragraph',
    block_id: 'budget-analysis-context',
    inlines: [
      budgetText(
        'budget-analysis-context-text',
        '在制定科学的预算方案时，如果仅凭主观意图设定额度，往往会忽略刚性支出的硬约束（如身体医疗、长期订阅等），导致预算在月初执行时面临极大的赤字压力。根据我从您的账本记录中提取的历史完整月度统计诊断，您原先设定的紧缩方案在以下几个关键分类上，存在明显的统计学低估风险：'
      ),
    ],
  },
  {
    type: 'heading',
    block_id: 'budget-analysis-table-heading',
    level: 3,
    inlines: [budgetText('budget-analysis-table-heading-text', '核心预算分类与历史统计对比')],
  },
  {
    type: 'table',
    block_id: budgetPlanTableBlockId,
    header: ['分类', '历史月均支出', 'P75（正常月份）', 'P90（尾部上限）', '统计学匹配度分析'].map(
      (label, index) => ({
        cell_id: `budget-analysis-header-${index}`,
        inlines: [budgetText(`budget-analysis-header-${index}-text`, label)],
      })
    ),
    rows: budgetPlanAnalysisRows.map((row, rowIndex) => [
      {
        cell_id: `budget-analysis-${rowIndex}-category-cell`,
        inlines: [budgetText(`budget-analysis-${rowIndex}-category`, row.category, ['strong'])],
      },
      ...budgetPlanMetricDefinitions.map((metric) => ({
        cell_id: `budget-analysis-${rowIndex}-${metric.key}-cell`,
        inlines: buildBudgetClaimInlines({
          blockId: budgetPlanTableBlockId,
          containerId: `budget-analysis-${rowIndex}-${metric.key}-cell`,
          claimKey: `budget-analysis-table-${rowIndex}-${metric.key}`,
          claimType: 'numeric',
          verifiability: 'verifiable',
          entityScope: row.category,
          segments: [{ type: 'evidence', evidenceId: `budget-analysis-${rowIndex}-${metric.key}` }],
        }),
      })),
      {
        cell_id: `budget-analysis-${rowIndex}-analysis-cell`,
        inlines: [budgetText(`budget-analysis-${rowIndex}-analysis`, row.analysis)],
      },
    ]),
  },
  { type: 'thematic_break', block_id: 'budget-analysis-divider' },
  {
    type: 'heading',
    block_id: 'budget-analysis-pressure-heading',
    level: 3,
    inlines: [budgetText('budget-analysis-pressure-heading-text', '刚性压力点定性剖析')],
  },
  {
    type: 'list',
    block_id: 'budget-analysis-pressure-list',
    ordered: true,
    start: 1,
    items: [
      {
        item_id: 'budget-analysis-pressure-housing',
        blocks: [
          {
            type: 'paragraph',
            block_id: 'budget-analysis-pressure-housing-paragraph',
            inlines: [
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-housing-paragraph',
                claimKey: 'budget-analysis-pressure-housing-values',
                claimType: 'comparative',
                verifiability: 'verifiable',
                entityScope: '住房',
                segments: [
                  { type: 'text', text: '住房：', marks: ['strong'] },
                  { type: 'text', text: '历史均值为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-0-mean' },
                  { type: 'text', text: '，P75 为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-0-p75' },
                  { type: 'text', text: '，P90 为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-0-p90' },
                  { type: 'text', text: '。' },
                ],
              }),
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-housing-paragraph',
                claimKey: 'budget-analysis-pressure-housing-interpretation',
                claimType: 'recommendation',
                verifiability: 'interpretive',
                entityScope: '住房',
                segments: [
                  {
                    type: 'text',
                    text: '三条分位线完全重合，说明这是刚性的月度约束；它不应该参与“压缩空间”的讨论。',
                  },
                ],
              }),
            ],
          },
        ],
      },
      {
        item_id: 'budget-analysis-pressure-food',
        blocks: [
          {
            type: 'paragraph',
            block_id: 'budget-analysis-pressure-food-paragraph',
            inlines: [
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-food-paragraph',
                claimKey: 'budget-analysis-pressure-food-values',
                claimType: 'comparative',
                verifiability: 'verifiable',
                entityScope: '餐饮',
                segments: [
                  { type: 'text', text: '餐饮：', marks: ['strong'] },
                  { type: 'text', text: '历史均值为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-1-mean' },
                  { type: 'text', text: '，P75 为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-1-p75' },
                  { type: 'text', text: '，P90 为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-1-p90' },
                  { type: 'text', text: '。' },
                ],
              }),
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-food-paragraph',
                claimKey: 'budget-analysis-pressure-food-interpretation',
                claimType: 'recommendation',
                verifiability: 'interpretive',
                entityScope: '餐饮',
                segments: [
                  {
                    type: 'text',
                    text: '目标放在 P75 附近是合理的，既保留日常弹性，也不把尾部外食月份写成固定额度。',
                  },
                ],
              }),
            ],
          },
        ],
      },
      {
        item_id: 'budget-analysis-pressure-health',
        blocks: [
          {
            type: 'paragraph',
            block_id: 'budget-analysis-pressure-health-paragraph',
            inlines: [
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-health-paragraph',
                claimKey: 'budget-analysis-pressure-health-values',
                claimType: 'comparative',
                verifiability: 'verifiable',
                entityScope: '身体',
                segments: [
                  { type: 'text', text: '身体与健康：', marks: ['strong'] },
                  { type: 'text', text: '历史均值为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-3-mean' },
                  { type: 'text', text: '，P90 已经到 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-3-p90' },
                  { type: 'text', text: '。' },
                ],
              }),
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-health-paragraph',
                claimKey: 'budget-analysis-pressure-health-interpretation',
                claimType: 'recommendation',
                verifiability: 'interpretive',
                entityScope: '身体',
                segments: [
                  {
                    type: 'text',
                    text: '这是低频高额右尾，不适合用均值硬压；更合理的做法是固定目标覆盖基础开销，再由 buffer 承接尾部。',
                  },
                ],
              }),
            ],
          },
        ],
      },
      {
        item_id: 'budget-analysis-pressure-variable-spend',
        blocks: [
          {
            type: 'paragraph',
            block_id: 'budget-analysis-pressure-variable-spend-paragraph',
            inlines: [
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-variable-spend-paragraph',
                claimKey: 'budget-analysis-pressure-variable-spend-values',
                claimType: 'comparative',
                verifiability: 'verifiable',
                entityScope: '购物与社交',
                segments: [
                  { type: 'text', text: '购物与社交：', marks: ['strong'] },
                  { type: 'text', text: '购物 P90 为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-2-p90' },
                  { type: 'text', text: '，社交 P90 为 ' },
                  { type: 'evidence', evidenceId: 'budget-analysis-7-p90' },
                  { type: 'text', text: '。' },
                ],
              }),
              ...buildBudgetClaimInlines({
                blockId: 'budget-analysis-pressure-variable-spend-paragraph',
                claimKey: 'budget-analysis-pressure-variable-spend-interpretation',
                claimType: 'recommendation',
                verifiability: 'interpretive',
                entityScope: '购物与社交',
                segments: [
                  {
                    type: 'text',
                    text: '这两类都是可控波动项，预算可以低于 P75，但必须承认执行上会牺牲部分非必要消费。',
                  },
                ],
              }),
            ],
          },
        ],
      },
    ],
  },
]

const budgetPlanAnalysisDocument: AnswerDocument = {
  schema_version: 2,
  document_id: BUDGET_ANALYSIS_DOCUMENT_ID,
  revision: 1,
  visibility: 'user',
  blocks: budgetPlanAnalysisBlocks,
  plain_text:
    'Demo，我已经把这版预算方案按演示用的完整统计口径重新跑了一遍。核心预算分类与历史统计对比。刚性压力点定性剖析。',
  digest: storyHash('budget-analysis-document-v1'),
}

const budgetPlanAnalysisAttribution: AttributionGraphSnapshot = {
  schema_version: 4,
  graph_id: 'budget-analysis-attribution-graph',
  run_id: BUDGET_ANALYSIS_RUN_ID,
  session_id: BUDGET_ANALYSIS_SESSION_ID,
  document_id: BUDGET_ANALYSIS_DOCUMENT_ID,
  revision: 1,
  sources: [
    {
      source_id: BUDGET_ANALYSIS_SOURCE_ID,
      source_kind: 'ledger',
      title: 'Historical complete-month budget distribution',
      source_revision: BUDGET_ANALYSIS_SOURCE_REVISION,
      captured_at: '2026-06-04T10:52:00+08:00',
      uri: null,
      content_hash: storyHash('budget-analysis-ledger-source'),
      metadata: { window: 'complete_months', currency: 'HKD' },
    },
  ],
  evidence: budgetPlanAnalysisEvidence,
  evidence_spans: budgetPlanAnalysisEvidence.map((evidence) => ({
    kind: 'structured',
    span_id: evidence.source_span_ids[0],
    source_id: BUDGET_ANALYSIS_SOURCE_ID,
    source_revision: BUDGET_ANALYSIS_SOURCE_REVISION,
    locator: evidence.locator,
    record_key: evidence.quantity?.entity_scope ?? null,
  })),
  claims: budgetPlanAnalysisClaims,
  answer_spans: budgetPlanAnalysisAnswerSpans,
  sentence_spans: [],
  citation_groups: [],
  edges: budgetPlanAnalysisEdges,
  assessments: budgetPlanAnalysisAssessments,
  formulas: [],
  issues: [],
  metrics: [
    {
      name: 'authoritative_claim_coverage',
      numerator: budgetPlanAnalysisAssessments.length,
      denominator: budgetPlanAnalysisClaims.length,
      value: '1',
    },
  ],
  graph_hash: storyHash('budget-analysis-attribution-graph-v1'),
}

export const BudgetPlanAnalysisResultBlock = () => (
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
                Worked for 44.7s
              </span>
            </button>
          </div>
          <div className="[&_table]:w-full [&_td:nth-child(1)]:w-[5.5rem] [&_td:nth-child(2)]:w-[9.5rem] [&_td:nth-child(2)]:whitespace-nowrap [&_td:nth-child(3)]:w-[9.5rem] [&_td:nth-child(3)]:whitespace-nowrap [&_td:nth-child(4)]:w-[9.5rem] [&_td:nth-child(4)]:whitespace-nowrap [&_td:nth-child(5)]:min-w-[24rem] [&_td:nth-child(5)]:whitespace-normal [&_th:nth-child(1)]:w-[5.5rem] [&_th:nth-child(2)]:w-[9.5rem] [&_th:nth-child(3)]:w-[9.5rem] [&_th:nth-child(4)]:w-[9.5rem] [&_th:nth-child(5)]:min-w-[24rem]">
            <AttributedAnswerRenderer
              source={{
                kind: 'canonical',
                itemId: budgetPlanAnalysisDocument.document_id,
                revealOrigin: 'immediate',
                document: budgetPlanAnalysisDocument,
                attribution: budgetPlanAnalysisAttribution,
              }}
            />
          </div>
        </article>
      </div>
    </div>
  </div>
)

const meta = {
  title: 'Chat/ToolPermissionCard',
  component: ToolPermissionCard,
  parameters: {
    layout: 'fullscreen',
  },
  decorators: [
    (Story, context) => {
      const isWideCanvas = context.id === 'chat-toolpermissioncard--budget-plan-analysis-result'
      const isComposerCanvas = context.id.endsWith('-composer')

      return (
        <QueryClientProvider client={queryClient}>
          <ToolPermissionCardLookupDataProvider value={TOOL_PERMISSION_LOOKUP_DATA}>
            <div
              className={cn(
                'vestry-compact-typography vestry-chat-typography vestry-text-primary min-h-screen [font-family:var(--font-family-sans)]',
                isWideCanvas || isComposerCanvas ? 'bg-white' : 'bg-zinc-100 px-6 py-8'
              )}
            >
              <div
                className={cn(
                  'mx-auto w-full',
                  isWideCanvas || isComposerCanvas ? 'max-w-none' : 'max-w-3xl'
                )}
              >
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

function PermissionComposerPreview({
  permission,
  isProcessing,
}: {
  permission: ToolPermissionState
  isProcessing: boolean
}) {
  const [input, setInput] = useState('')
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [files, setFiles] = useState<ChatFileAttachment[]>([])
  const [model, setModel] = useState('glm-5.2-effort-high')
  const [permissionStage, setPermissionStage] = useState<
    'pending' | VestryDecisionOutcome | 'dismissed'
  >('pending')
  const prefersReducedMotion = useReducedMotion()

  useEffect(() => {
    if (permissionStage === 'pending' || permissionStage === 'dismissed') return
    const timeoutId = window.setTimeout(
      () => setPermissionStage('dismissed'),
      VESTRY_DECISION_VISIBLE_MS
    )

    return () => window.clearTimeout(timeoutId)
  }, [permissionStage])

  return (
    <div className="flex min-h-screen items-end justify-center bg-white px-8 pb-8 pt-24">
      <div className="w-full max-w-3xl">
        <AnimatePresence mode="wait">
          {permissionStage === 'pending' ? (
            <motion.div
              key={permission.callId}
              initial={{
                opacity: 0,
                scale: prefersReducedMotion ? 1 : 0.98,
              }}
              animate={{ opacity: 1, scale: 1 }}
              exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
              transition={{
                duration: prefersReducedMotion ? 0.12 : 0.2,
                ease: 'easeInOut',
              }}
              className="w-full"
            >
              <div className="mx-auto mb-2 w-full max-w-[700px]">
                <ToolPermissionCard
                  permission={permission}
                  onDecision={async (_callId, approved) =>
                    setPermissionStage(approved ? 'authorized' : 'declined')
                  }
                />
              </div>
            </motion.div>
          ) : permissionStage !== 'dismissed' ? (
            <motion.div
              key={permissionStage}
              initial={{
                opacity: 0,
                scale: prefersReducedMotion ? 1 : 0.98,
              }}
              animate={{ opacity: 1, scale: 1 }}
              exit={prefersReducedMotion ? { opacity: 0, scale: 1 } : { opacity: 0, scale: 0.98 }}
              transition={{
                duration: prefersReducedMotion ? 0.12 : 0.2,
                ease: 'easeInOut',
              }}
              className="mx-auto mb-2 w-fit"
            >
              <VestryDecisionPill outcome={permissionStage} />
            </motion.div>
          ) : null}
        </AnimatePresence>
        <ChatInput
          images={images}
          setImages={setImages}
          files={files}
          setFiles={setFiles}
          input={input}
          setInput={setInput}
          mentions={[]}
          setMentions={noop}
          isProcessing={isProcessing}
          handleSend={noop}
          onStopGeneration={noop}
          model={model}
          onModelChange={setModel}
          dropUp
        />
      </div>
    </div>
  )
}

export const DreamAuthorizationComposer: Story = {
  render: () => <PermissionComposerPreview permission={dreamProfilePermission} isProcessing />,
}

export const MemoryAuthorizationComposer: Story = {
  render: () => <PermissionComposerPreview permission={memoryPermission} isProcessing />,
}

export const AutomationAuthorizationComposer: Story = {
  render: () => <PermissionComposerPreview permission={automationPermission} isProcessing />,
}

function ProposalAuthorizationComposerPreview({
  buildGroup,
}: {
  buildGroup: () => ProposalGroupView
}) {
  const [proposalGroup, setProposalGroup] = useState(buildGroup)
  const [decisionContainer, setDecisionContainer] = useState<HTMLDivElement | null>(null)
  const [input, setInput] = useState('')
  const [images, setImages] = useState<ChatImageAttachment[]>([])
  const [files, setFiles] = useState<ChatFileAttachment[]>([])
  const [model, setModel] = useState('glm-5.2-effort-high')

  const decide = async (approved: boolean) => {
    setProposalGroup((current) => ({
      ...current,
      status: approved ? 'approved' : 'rejected',
      approved_at: approved ? new Date().toISOString() : null,
      items: current.items.map((item) => ({
        ...item,
        status: approved ? 'approved' : 'rejected',
      })),
    }))
  }

  return (
    <div className="flex min-h-screen items-end justify-center bg-white px-8 pb-8 pt-24">
      <div className="w-full max-w-3xl">
        <div className="mb-6">
          <ToolPermissionCard
            proposalGroup={proposalGroup}
            messageId={42}
            canAct
            decisionContainer={decisionContainer}
            onApproveProposalGroup={async () => decide(true)}
            onRejectProposalGroup={async () => decide(false)}
            onEditProposalGroupItem={noop}
          />
        </div>
        <div ref={setDecisionContainer} className="mx-auto mb-2 w-full max-w-[700px]" />
        <ChatInput
          images={images}
          setImages={setImages}
          files={files}
          setFiles={setFiles}
          input={input}
          setInput={setInput}
          mentions={[]}
          setMentions={noop}
          isProcessing
          handleSend={noop}
          onStopGeneration={noop}
          model={model}
          onModelChange={setModel}
          dropUp
        />
      </div>
    </div>
  )
}

export const TransactionAuthorizationComposer: Story = {
  render: () => (
    <ProposalAuthorizationComposerPreview buildGroup={() => buildProposalGroup(['固定支出'])} />
  ),
}

export const InstallmentAuthorizationComposer: Story = {
  render: () => <ProposalAuthorizationComposerPreview buildGroup={buildInstallmentProposalGroup} />,
}

export const GoalAuthorizationComposer: Story = {
  render: () => (
    <ProposalAuthorizationComposerPreview buildGroup={buildGoalDefinitionProposalGroup} />
  ),
}

export const AccountReconciliationAuthorizationComposer: Story = {
  render: () => (
    <ProposalAuthorizationComposerPreview buildGroup={buildAccountReconciliationProposalGroup} />
  ),
}

export const AllProposalCards: Story = {
  render: () => (
    <div className="flex flex-col gap-12 pb-12">
      {proposalGallery.map(([label, proposalGroup]) => (
        <section key={label} className="flex flex-col gap-3">
          <p className="px-1 text-[11px] font-medium tracking-[0.08em] text-zinc-500 uppercase">
            {label}
          </p>
          <ToolPermissionCard
            proposalGroup={proposalGroup}
            messageId={42}
            canAct={proposalGroup.status === 'pending'}
            onApproveProposalGroup={noop}
            onApproveProposalGroupItem={noop}
            onRejectProposalGroup={noop}
            onRejectProposalGroupItem={noop}
            onEditProposalGroupItem={noop}
          />
        </section>
      ))}
    </div>
  ),
}

function ApprovalMorphPreview() {
  const [decisionContainer, setDecisionContainer] = useState<HTMLDivElement | null>(null)
  const [proposalGroup, setProposalGroup] = useState(() => buildProposalGroup(['固定支出']))

  const approve = async () => {
    await new Promise<void>((resolve) => window.setTimeout(resolve, 320))
    setProposalGroup((current) => ({
      ...current,
      status: 'approved',
      approved_at: new Date().toISOString(),
      items: current.items.map((item) => ({ ...item, status: 'approved' })),
    }))
  }

  const reject = async () => {
    await new Promise<void>((resolve) => window.setTimeout(resolve, 320))
    setProposalGroup((current) => ({
      ...current,
      status: 'rejected',
      items: current.items.map((item) => ({ ...item, status: 'rejected' })),
    }))
  }

  const reset = () => {
    setProposalGroup(buildProposalGroup(['固定支出']))
  }

  return (
    <div className="flex flex-col gap-5">
      <ToolPermissionCard
        proposalGroup={proposalGroup}
        decisionContainer={decisionContainer}
        messageId={42}
        canAct={proposalGroup.status === 'pending'}
        onApproveProposalGroup={approve}
        onRejectProposalGroup={reject}
        onEditProposalGroupItem={noop}
      />
      <div ref={setDecisionContainer} />
      <button
        type="button"
        className="self-center rounded-full px-3 py-1.5 text-[12px] font-normal text-zinc-500 transition-colors hover:bg-white hover:text-zinc-900"
        onClick={reset}
      >
        Reset animation
      </button>
    </div>
  )
}

export const ApprovalMorph: Story = {
  render: () => <ApprovalMorphPreview />,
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

export const AccountReconciliation: Story = {
  args: {
    proposalGroup: buildAccountReconciliationProposalGroup(),
    messageId: 42,
    canAct: true,
    onApproveProposalGroup: noop,
    onRejectProposalGroup: noop,
    onEditProposalGroupItem: noop,
  },
}

export const GoalDefinition: Story = {
  args: {
    proposalGroup: buildGoalDefinitionProposalGroup(),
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

export const ReadOnlyApproved: Story = {
  args: {
    proposalGroup: readonlyTransactionGroup,
    messageId: 42,
    canAct: false,
  },
}
