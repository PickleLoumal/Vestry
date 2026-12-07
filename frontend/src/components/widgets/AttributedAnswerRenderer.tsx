import { gmailCitationPreview } from './gmailCitationPreview'
import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { ChatSourceLink } from '@/components/chat/ChatSourceLink'
import { pluginForSource } from '@/lib/pluginPresentation'
import { SourceFavicon } from './SourceFavicon'
import { webCitationExcerpt } from './webCitationExcerpt'
import { webPublicationDate } from './webPublicationDate'
import { createRevealProjection } from './answerRevealProjection'
import {
  answerMarkdownParser, LIVE_EVIDENCE_MARKER, splitStreamingMarkdown, type ParsedStreamingMarkdown,
} from './answerMarkdown'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { GenUiArtifact, latestGenUiArtifacts } from '@/components/genui/GenUiArtifact'
import {
  CalculatorIcon,
  Calendar03Icon,
  CalendarCheckIn01Icon,
  CalendarMinus01Icon,
  Cash01Icon,
  ChartAnalysisIcon,
  ChartAverageIcon,
  CreditCardIcon,
  File01Icon,
  FilterMailIcon,
  Globe02Icon,
  HashtagIcon,
  Link01Icon,
  RepeatIcon,
  SecurityCheckIcon,
  SourceCodeIcon,
  WalletCardsIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { GENUI_MIME } from '@vestry/runtime-contracts'
import { motion, useReducedMotion } from 'framer-motion'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { Fragment, type ReactNode, memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { toHast } from 'mdast-util-to-hast'
import { toJsxRuntime } from 'hast-util-to-jsx-runtime'
import { jsx } from 'react/jsx-runtime'
import type { Root as MdastRoot } from 'mdast'

import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { MoneyDisplayParts } from '@/components/common/MoneyParts'
import {
  DetailPropertyRow,
  MetaStaticPill,
  ReviewDetailSection,
} from '@/components/transactions/review-detail'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { defaultColorForName } from '@/features/categories/categoryTree'
import {
  POST_HOC_VERIFICATION_CHARACTER_STAGGER_MS,
  POST_HOC_VERIFICATION_WAVE_CYCLES,
  POST_HOC_VERIFICATION_WAVE_DURATION_MS,
  POST_HOC_VERIFICATION_WAVE_REPEAT_DELAY_MS,
} from '@/lib/postHocVerificationAnimation'
import { postHocVerifiableNumericEvidenceIds } from '@/lib/postHocVerificationCoverage'
import { cn } from '@/lib/utils'
import { usePageVisibility } from '@/lib/pageVisibility'
import { ArtifactIntegrityError, customFetchBlob } from '@/shared/api/fetcher'
import type { PostHocVerificationResult } from '@/shared/api/posthocVerification'
import type { ArtifactPayload } from '@/shared/api/streaming'
import {
  type AnswerBlock,
  type AnswerDocument,
  type AttributedAnswer,
  type AttributionGraphSnapshot,
  type ClaimAssessment,
  type EvidenceItem,
  type InlineNode,
  type MaterializedToolEvidence,
  ProtocolViolation,
  attributedAnswerDisplaySpans,
  evidenceDisplayValue,
  evidenceAmountDisplay,
} from '@vestry/runtime-contracts'
import { answerPresentation } from './answerPresentation'
import { createLiveEvidenceIndex, resolveLiveEvidenceReferences } from './liveEvidenceReferences'
export { resolveLiveEvidenceReferences } from './liveEvidenceReferences'
import { EVIDENCE_DETAIL_PILL_CLASS } from './evidenceDetailStyles'

type EvidenceGraphContext = Pick<
  AttributionGraphSnapshot,
  | 'sources'
  | 'evidence_spans'
  | 'claims'
  | 'sentence_spans'
  | 'citation_groups'
  | 'edges'
  | 'formulas'
>

type RenderContext = {
  attribution: EvidenceGraphContext
  displaySpans: Map<string, string>
  evidenceById: Map<string, EvidenceItem>
  assessmentByClaimId: Map<string, ClaimAssessment>
  verifiedConfidenceByEvidenceId: Map<string, 0 | 1>
  postHocCheckedEvidenceIds: Set<string>
  postHocVerifiedEvidenceIds: Set<string>
  verifyingEvidenceIds: Set<string>
  postHocVerificationPending: boolean
  artifactsById: Map<string, ArtifactPayload>
  renderArtifactRef?: (artifact: ArtifactPayload) => ReactNode
  renderProposalRef?: (groupId: string) => ReactNode
  onEvidenceSelect?: (evidenceId: string) => void
  initialOpenEvidenceId?: string
}

export const pendingAnswerItemId = (messageId: number): string => `pending:${messageId}`

export const isPendingAnswerItemId = (itemId: string): boolean => itemId.startsWith('pending:')

export type AttributedAnswerSource =
  | {
      kind: 'preview'
      itemId: string
      revealOrigin: 'live' | 'immediate'
      markdown: string
      liveEvidence: MaterializedToolEvidence[]
    }
  | {
      /** Validated at the transcript store's wire or replica boundary. */
      kind: 'canonical'
      itemId: string
      revealOrigin: 'live' | 'immediate'
      document: AnswerDocument
      attribution: AttributionGraphSnapshot
    }

export interface AttributedAnswerRendererProps {
  source: AttributedAnswerSource
  artifacts?: ArtifactPayload[]
  renderArtifactRef?: (artifact: ArtifactPayload) => ReactNode
  /** Return false to intentionally omit a card; null/undefined means unresolved. */
  renderProposalRef?: (groupId: string) => ReactNode
  onEvidenceSelect?: (evidenceId: string) => void
  postHocVerification?: PostHocVerificationResult | null
  postHocVerificationPending?: boolean
  /** Terminal previews retain their text without claiming ongoing verification. */
  streamComplete?: boolean
  /** The canonical body has finished revealing, not merely receiving its stream. */
  onRevealComplete?: (documentDigest: string) => void
  /** Opens the matching production evidence popover on first render, for embedded demos. */
  initialOpenEvidenceId?: string
  className?: string
}

const confidenceLevel = (confidence: number): MatchConfidence => {
  if (confidence >= 0.8) return 'high'
  if (confidence >= 0.5) return 'medium'
  return 'low'
}

const metadataValue = (item: EvidenceItem, key: string): unknown => {
  if (key in item.metadata) return item.metadata[key]
  const detail = item.metadata.detail
  if (detail && typeof detail === 'object' && !Array.isArray(detail) && key in detail) {
    return detail[key as keyof typeof detail]
  }
  return undefined
}

const metadataString = (item: EvidenceItem, key: string): string | null => {
  const value = metadataValue(item, key)
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

const metadataNumber = (item: EvidenceItem, key: string): number | null => {
  const value = metadataValue(item, key)
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value !== 'string' || !value.trim()) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

const metadataBoolean = (item: EvidenceItem, key: string): boolean | null => {
  const value = metadataValue(item, key)
  if (typeof value === 'boolean') return value
  if (typeof value !== 'string') return null
  if (value.trim().toLowerCase() === 'true') return true
  if (value.trim().toLowerCase() === 'false') return false
  return null
}

const metadataStrings = (item: EvidenceItem, key: string): string[] => {
  const value = metadataValue(item, key)
  if (!Array.isArray(value)) return []
  return value.flatMap((entry) => (typeof entry === 'string' && entry.trim() ? [entry.trim()] : []))
}

const metadataFirstString = (item: EvidenceItem, key: string): string | null => {
  const value = metadataValue(item, key)
  if (!Array.isArray(value)) return null
  const firstString = value.find((entry) => typeof entry === 'string' && entry.trim())
  return typeof firstString === 'string' ? firstString.trim() : null
}

const metadataStringAt = (item: EvidenceItem, key: string, index: number): string | null => {
  const value = metadataValue(item, key)
  if (!Array.isArray(value)) return null
  const entry = value[index]
  return typeof entry === 'string' && entry.trim() ? entry.trim() : null
}

const accountIdentityFromEvidence = (item: EvidenceItem, fallbackName?: string | null) => {
  const name = metadataString(item, 'account_name') ?? fallbackName?.trim() ?? null
  if (!name) return null
  return {
    id: metadataString(item, 'account_id') ?? '',
    name,
    card_network: metadataString(item, 'card_network'),
    card_last4: metadataString(item, 'card_last4'),
  }
}

type EvidenceAccountIdentity = NonNullable<ReturnType<typeof accountIdentityFromEvidence>>

const EvidenceAccountPill = ({ account }: { account: EvidenceAccountIdentity }) => (
  <AccountMentionPill
    compact
    mention={{
      type: 'account',
      id: account.id,
      label_snapshot: account.name,
      card_last4: account.card_last4,
      card_network: account.card_network,
    }}
    disabled={!account.id}
  />
)

const humanizeMetadataKey = (key: string): string => {
  if (key === 'period') return 'Period'
  if (key === 'category_type') return 'Category behavior'
  if (key === 'active_months') return 'Months with spending'
  if (key === 'zero_months') return 'Months with no spending'
  if (key === 'classification_basis') return 'Classification basis'
  return key.replace(/[_-]+/g, ' ').replace(/^./, (character) => character.toUpperCase())
}

const humanizeMetadataValue = (value: string): string => {
  const trimmed = value.trim()
  const completeMonths = /^last_(\d+)_complete_months$/i.exec(trimmed)
  if (completeMonths) return `Last ${completeMonths[1]} complete months`

  const knownValue = new Map([
    ['variable_observed', 'Variable spending'],
    ['sparse_observed', 'Occasional spending'],
    ['fixed_candidate', 'Potential recurring spending'],
    ['varies_across_complete_months', 'Varies across complete months'],
    ['one_or_fewer_active_months', 'One or fewer months with spending'],
    ['same_amount_each_complete_month', 'Same amount each complete month'],
  ]).get(trimmed.toLowerCase())
  if (knownValue) return knownValue

  return trimmed.replace(/_/g, ' ').replace(/^./, (character) => character.toUpperCase())
}

type MethodProperty = {
  key: string
  metadataKey: string
  label: string
  value: string
}

const methodProperties = (item: EvidenceItem): MethodProperty[] => {
  const method = metadataString(item, 'calculation_method')
  if (!method) return []

  return method
    .split(';')
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part, index) => {
      const assignment = /^([a-z][a-z0-9_-]*)\s*=\s*(.+)$/i.exec(part)
      if (!assignment) {
        return {
          key: `method-${index}`,
          metadataKey: 'method',
          label: 'Method',
          value: humanizeMetadataValue(part),
        }
      }
      return {
        key: `${assignment[1]}-${index}`,
        metadataKey: assignment[1],
        label: humanizeMetadataKey(assignment[1]),
        value: humanizeMetadataValue(assignment[2]),
      }
    })
}

const categoryEvidenceLabel = (item: EvidenceItem): string | null => {
  const metricType = metadataString(item, 'metric_type')
  const group = metadataString(item, 'group')
  if (metricType === 'expense_category' || group === 'expense_category') {
    return metadataString(item, 'category')
  }
  if (
    group === 'budget_category' ||
    group === 'budget_category_distribution' ||
    group === 'budget_category_monthly'
  ) {
    return metadataString(item, 'category') ?? metadataFirstString(item, 'raw_fields')
  }
  return null
}

const evidenceDisplayLabel = (item: EvidenceItem): string =>
  categoryEvidenceLabel(item) ?? item.label

const evidencePeriodLabel = (item: EvidenceItem): string | null => {
  const startDate = metadataString(item, 'period_start_date') ?? metadataString(item, 'as_of')
  const endDate = metadataString(item, 'period_end_date') ?? metadataString(item, 'horizon_date')
  if (startDate && endDate) {
    return startDate === endDate ? startDate : `${startDate} – ${endDate}`
  }
  if (startDate || endDate) return startDate ?? endDate

  const period = metadataString(item, 'period_label') ?? metadataString(item, 'period')
  if (period) return humanizeMetadataValue(period)
  if (metadataString(item, 'group') === 'budget_category_monthly') {
    return metadataStringAt(item, 'raw_fields', 1)
  }
  return methodProperties(item).find(({ metadataKey }) => metadataKey === 'period')?.value ?? null
}

const EvidenceOptionLabel = ({ item }: { item: EvidenceItem }) => {
  const description = metadataString(item, 'transaction_description')
  const transactionDate = metadataString(item, 'transaction_date')
  const periodLabel = evidencePeriodLabel(item)

  const currency = item.quantity?.currency
  const currencySuffix = currency ? new RegExp(`\\s*\\(${currency}\\)\\s*$`, 'i') : null
  const metricLabel = currencySuffix
    ? evidenceDisplayLabel(item).replace(currencySuffix, '')
    : evidenceDisplayLabel(item)
  const label =
    description ??
    (!transactionDate && periodLabel
      ? metricLabel.replace(`: ${periodLabel}`, '')
      : metricLabel)

  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="min-w-0 truncate text-foreground">{label}</span>
      {transactionDate ? (
        <span className="shrink-0 text-[11px] tabular-nums text-subtle">{transactionDate}</span>
      ) : null}
      {!transactionDate && periodLabel ? (
        <span className="shrink-0 text-[11px] tabular-nums text-subtle">{periodLabel}</span>
      ) : null}
    </span>
  )
}

const EvidenceOptionValue = ({ item }: { item: EvidenceItem }) => (
  <MoneyDisplayParts value={evidenceDisplayValue(item)} />
)

const isSafeHref = (href: string): boolean =>
  href.startsWith('/') || href.startsWith('#') || /^(https?:|mailto:)/i.test(href)

const renderMath = (value: string, displayMode: boolean): string =>
  katex.renderToString(value, { displayMode, throwOnError: false, strict: 'warn' })

const MathMarkup = ({ value, displayMode }: { value: string; displayMode: boolean }) => {
  const html = useMemo(() => renderMath(value, displayMode), [displayMode, value])
  const Tag = displayMode ? 'div' : 'span'
  return (
    <Tag
      className={cn(
        '[&_.katex-error]:text-red-ink',
        displayMode && 'my-5 overflow-x-auto py-1 [&_.katex-display]:my-0'
      )}
      // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX produces markup from a non-executable math string.
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

const Marked = ({ marks, children }: { marks: string[]; children: ReactNode }) => {
  let node = children
  for (const mark of marks) {
    if (mark === 'strong') node = <strong className="font-semibold text-foreground">{node}</strong>
    if (mark === 'emphasis') node = <em>{node}</em>
    if (mark === 'strikethrough') node = <del>{node}</del>
    if (mark === 'code') {
      node = <code className={answerPresentation.inlineCode}>{node}</code>
    }
  }
  return node
}

const evidenceValueTextClass = (
  assessment: ClaimAssessment | undefined,
  wasPostHocVerified: boolean
): string => {
  if (wasPostHocVerified) return 'text-amber-ink'
  if (assessment?.status === 'contradicted') return 'text-red-ink'
  if (
    !valueBindingChecked(assessment) &&
    (assessment?.status === 'unsupported' || assessment?.status === 'unverifiable')
  ) {
    return 'text-amber-ink'
  }
  return 'text-foreground'
}

const evidenceValueDecorationClass = (assessment: ClaimAssessment | undefined): string => {
  if (assessment?.status === 'contradicted') {
    return 'decoration-red-400 hover:decoration-red-ink'
  }
  if (
    !valueBindingChecked(assessment) &&
    (assessment?.status === 'unsupported' || assessment?.status === 'unverifiable')
  ) {
    return 'decoration-amber-400 hover:decoration-amber-ink'
  }
  return 'decoration-subtle hover:decoration-foreground'
}

const PostHocConfidenceShield = ({
  label,
  title,
}: {
  label: string
  title: string
}) => (
  <span
    aria-label={label}
    className="inline-flex size-[15px] items-center justify-center text-amber-ink"
    data-posthoc-confidence="checked"
    title={title}
  >
    <HugeiconsIcon icon={SecurityCheckIcon} size={15} strokeWidth={1.6} aria-hidden />
  </span>
)

const formatTransactionEvidenceDate = (value: string): string => {
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return value
  return new Date(year, month - 1, day).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

const transactionEvidenceId = (item: EvidenceItem): string | null =>
  metadataString(item, 'transaction_id')

const hasTransactionEvidenceDetails = (item: EvidenceItem): boolean =>
  transactionEvidenceId(item) !== null &&
  metadataString(item, 'transaction_description') !== null &&
  metadataString(item, 'transaction_date') !== null

const TransactionEvidenceDetails = ({
  item,
}: {
  item: EvidenceItem
}) => {
  const transactionDate = metadataString(item, 'transaction_date')
  const account = accountIdentityFromEvidence(item)
  const transactionType = metadataString(item, 'transaction_type')
  const category = metadataString(item, 'category')
  const typeLabel = transactionType
    ? `${transactionType.charAt(0).toUpperCase()}${transactionType.slice(1)}`
    : null

  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Amount"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <MoneyDisplayParts
            value={evidenceAmountDisplay(item, 'transaction_amount') ?? evidenceDisplayValue(item)}
          />
        </DetailPropertyRow>
        {transactionDate ? (
          <DetailPropertyRow
            label="Date"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {formatTransactionEvidenceDate(transactionDate)}
          </DetailPropertyRow>
        ) : null}
        {account ? (
          <DetailPropertyRow
            label="Account"
            icon={<HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <EvidenceAccountPill account={account} />
          </DetailPropertyRow>
        ) : null}
        {typeLabel ? (
          <DetailPropertyRow
            label="Classification"
            icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <MetaStaticPill
              testId="citation-transaction-type"
              label={typeLabel}
              className={EVIDENCE_DETAIL_PILL_CLASS}
            />
          </DetailPropertyRow>
        ) : null}
        {category ? (
          <DetailPropertyRow
            label="Category"
            icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <MetaStaticPill
              testId="citation-transaction-category"
              label={category}
              leading={<CategoryTreeMarker color={defaultColorForName(category)} />}
              className={EVIDENCE_DETAIL_PILL_CLASS}
            />
          </DetailPropertyRow>
        ) : null}
      </dl>
    </div>
  )
}

type EvidenceDetailKind =
  | 'transaction'
  | 'account'
  | 'statement'
  | 'subscription'
  | 'installment'
  | 'payment'
  | 'calculation'
  | 'aggregate'
  | 'external'
  | 'quote'

const EVIDENCE_DETAIL_TYPE_LABEL: Partial<Record<EvidenceDetailKind, string>> = {
  transaction: 'Transaction',
  account: 'Account',
  statement: 'Statement',
  subscription: 'Subscription',
  installment: 'Installment',
  payment: 'Payment',
}

const MethodPropertyRows = ({
  item,
  excludeLabels = [],
}: {
  item: EvidenceItem
  excludeLabels?: string[]
}) => {
  const excluded = new Set(excludeLabels)
  const properties = methodProperties(item).filter(({ label }) => !excluded.has(label))

  const iconForMetadataKey = (metadataKey: string) => {
    if (metadataKey === 'period') return Calendar03Icon
    if (metadataKey === 'category_type') return ChartAverageIcon
    if (metadataKey === 'active_months') return CalendarCheckIn01Icon
    if (metadataKey === 'zero_months') return CalendarMinus01Icon
    if (metadataKey === 'classification_basis') return ChartAnalysisIcon
    return CalculatorIcon
  }

  return properties.map(({ key, metadataKey, label, value }) => (
    <DetailPropertyRow
      key={key}
      label={label}
      icon={
        <HugeiconsIcon
          icon={iconForMetadataKey(metadataKey)}
          size={14}
          strokeWidth={1.7}
          data-evidence-property-icon={metadataKey}
        />
      }
      className="min-h-[30px]"
    >
      <span className="leading-[18px] text-secondary-text">{value}</span>
    </DetailPropertyRow>
  ))
}

const formulaForEvidence = (item: EvidenceItem, context: RenderContext) =>
  context.attribution.formulas.find((formula) => formula.output_evidence_id === item.evidence_id) ??
  null

const sourceForEvidence = (item: EvidenceItem, context: RenderContext) => {
  const sourceIds = new Set(
    context.attribution.evidence_spans
      .filter((span) => item.source_span_ids.includes(span.span_id))
      .map((span) => span.source_id)
  )
  return context.attribution.sources.find((source) => sourceIds.has(source.source_id)) ?? null
}

const textSpanForEvidence = (item: EvidenceItem, context: RenderContext) =>
  context.attribution.evidence_spans.find(
    (span) => span.kind === 'text' && item.source_span_ids.includes(span.span_id)
  ) ?? null

const AGGREGATE_EVIDENCE_GROUPS = new Set([
  'balance',
  'cashflow',
  'budget_cashflow',
  'budget_category',
  'budget_category_distribution',
  'budget_category_monthly',
  'budget_plan_summary',
  'budget_plan_calendar',
  'budget_plan_pace',
  'expense_trend',
  'upcoming_payments_summary',
])

const entityEvidenceDetailKind = (item: EvidenceItem): EvidenceDetailKind | null => {
  const entityType = metadataString(item, 'entity_type')
  const sourceType = metadataString(item, 'source_type')
  if (entityType === 'payment_obligation_summary') return null
  if (entityType === 'account' && metadataString(item, 'account_id') !== null) return 'account'
  if (
    (entityType === 'statement' || sourceType === 'card_statement') &&
    metadataString(item, 'due_date') !== null
  ) {
    return 'statement'
  }
  if (entityType === 'subscription' || sourceType === 'subscription') return 'subscription'
  if (entityType === 'installment' || sourceType === 'installment') return 'installment'
  if (
    entityType === 'payment_obligation' ||
    (entityType === 'payment' && metadataString(item, 'due_date') !== null)
  ) {
    return 'payment'
  }
  return null
}

const isAggregateEvidence = (item: EvidenceItem): boolean => {
  const group = metadataString(item, 'group')
  return [
    metadataString(item, 'metric_type') !== null,
    metadataString(item, 'budget_scope') !== null,
    group !== null && (AGGREGATE_EVIDENCE_GROUPS.has(group) || group.startsWith('budget_plan_')),
    metadataString(item, 'api_endpoint') === 'ledger_sql/get_net_worth',
    metadataString(item, 'entity_scope') === 'budget_plan',
    (item.source === 'ledger' || item.source === 'quant') &&
      Boolean(evidencePeriodLabel(item) || metadataString(item, 'calculation_method')),
  ].some(Boolean)
}

const evidenceDetailKind = (
  item: EvidenceItem,
  context: RenderContext
): EvidenceDetailKind | null => {
  if (hasTransactionEvidenceDetails(item)) return 'transaction'
  const entityKind = entityEvidenceDetailKind(item)
  if (entityKind) return entityKind
  if (item.source === 'user') return 'quote'
  if (item.source === 'web' || item.source === 'market' || metadataString(item, 'url') !== null) {
    return 'external'
  }
  if (item.kind === 'quote' && textSpanForEvidence(item, context)) return 'quote'
  if (
    formulaForEvidence(item, context) ||
    item.kind === 'calculation' ||
    (item.source === 'calc' && metadataString(item, 'calculation_method') !== null)
  ) {
    return 'calculation'
  }
  if (isAggregateEvidence(item)) return 'aggregate'
  return null
}

const AccountEvidenceDetails = ({ item }: { item: EvidenceItem }) => {
  const account = accountIdentityFromEvidence(item, item.label)
  if (!account) throw new ProtocolViolation('Account evidence is missing its identity')
  const accountType = metadataString(item, 'account_type')
  const lastActivity = metadataString(item, 'last_activity_date')
  const currency = item.quantity?.currency ?? metadataString(item, 'currency')
  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Balance"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceOptionValue item={item} />
        </DetailPropertyRow>
        <DetailPropertyRow
          label="Account"
          icon={<HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceAccountPill account={account} />
        </DetailPropertyRow>
        {accountType ? (
          <DetailPropertyRow
            label="Type"
            icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <MetaStaticPill
              testId="citation-account-type"
              label={humanizeMetadataValue(accountType)}
              className={EVIDENCE_DETAIL_PILL_CLASS}
            />
          </DetailPropertyRow>
        ) : null}
        {lastActivity ? (
          <DetailPropertyRow
            label="Last activity"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {formatTransactionEvidenceDate(lastActivity)}
          </DetailPropertyRow>
        ) : null}
        {currency ? (
          <DetailPropertyRow
            label="Currency"
            icon={<HugeiconsIcon icon={Globe02Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {currency}
          </DetailPropertyRow>
        ) : null}
      </dl>
    </div>
  )
}

const StatementSnapshotRows = ({ item }: { item: EvidenceItem }) => {
  const currency = item.quantity?.currency ?? metadataString(item, 'currency')
  const closingDate = metadataString(item, 'closing_date')
  const statementBalance = evidenceAmountDisplay(item, 'statement_balance')
  const minimumPaymentDue = evidenceAmountDisplay(item, 'minimum_payment_due')
  const settledAmount = evidenceAmountDisplay(item, 'settled_amount')

  return (
    <>
      {closingDate ? (
        <DetailPropertyRow
          label="Closing date"
          icon={<HugeiconsIcon icon={CalendarCheckIn01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          {formatTransactionEvidenceDate(closingDate)}
        </DetailPropertyRow>
      ) : null}
      {statementBalance !== null && currency ? (
        <DetailPropertyRow
          label="Statement balance"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <MoneyDisplayParts value={statementBalance} />
        </DetailPropertyRow>
      ) : null}
      {minimumPaymentDue !== null && currency ? (
        <DetailPropertyRow
          label="Minimum payment"
          icon={<HugeiconsIcon icon={CalculatorIcon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <MoneyDisplayParts value={minimumPaymentDue} />
        </DetailPropertyRow>
      ) : null}
      {settledAmount !== null && currency ? (
        <DetailPropertyRow
          label="Settled"
          icon={<HugeiconsIcon icon={SecurityCheckIcon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <MoneyDisplayParts value={settledAmount} />
        </DetailPropertyRow>
      ) : null}
    </>
  )
}

const StatementEvidenceDetails = ({ item }: { item: EvidenceItem }) => {
  const account = accountIdentityFromEvidence(item)
  const amountKind = metadataString(item, 'amount_kind')
  const dueDate = metadataString(item, 'due_date')
  const status = metadataString(item, 'status')
  const amountPresentation =
    amountKind === 'open_cycle_forecast'
      ? { amountLabel: 'Projected amount', dateLabel: 'Projected due' }
      : amountKind === 'open_cycle_new_charges'
        ? { amountLabel: 'New charges', dateLabel: 'Projected due' }
        : amountKind === 'settlement_remaining_due'
          ? { amountLabel: 'Remaining due', dateLabel: 'Due date' }
          : { amountLabel: 'Statement amount', dateLabel: 'Date' }
  return (
    <div>
      <dl>
        <DetailPropertyRow
          label={amountPresentation.amountLabel}
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceOptionValue item={item} />
        </DetailPropertyRow>
        {dueDate ? (
          <DetailPropertyRow
            label={amountPresentation.dateLabel}
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {formatTransactionEvidenceDate(dueDate)}
          </DetailPropertyRow>
        ) : null}
        <StatementSnapshotRows item={item} />
        {account ? (
          <DetailPropertyRow
            label="Account"
            icon={<HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <EvidenceAccountPill account={account} />
          </DetailPropertyRow>
        ) : null}
        {status ? (
          <DetailPropertyRow
            label="Status"
            icon={<HugeiconsIcon icon={SecurityCheckIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <MetaStaticPill
              testId="citation-statement-status"
              label={humanizeMetadataValue(status)}
              className={EVIDENCE_DETAIL_PILL_CLASS}
            />
          </DetailPropertyRow>
        ) : null}
        <MethodPropertyRows item={item} />
      </dl>
    </div>
  )
}

const paymentObligationSnapshot = (item: EvidenceItem) => {
  const currency = item.quantity?.currency ?? metadataString(item, 'currency')
  const active = metadataBoolean(item, 'active')
  const status =
    metadataString(item, 'status') ?? (active === null ? null : active ? 'active' : 'inactive')
  const paymentNumber = metadataNumber(item, 'payment_number')
  const installmentsTotal = metadataNumber(item, 'installments_total')
  const installmentsPaid = metadataNumber(item, 'installments_paid')
  const remainingPayments = metadataNumber(item, 'remaining_payments')
  const progress =
    paymentNumber !== null && installmentsTotal !== null
      ? `Payment ${paymentNumber} of ${installmentsTotal}`
      : installmentsPaid !== null && installmentsTotal !== null
        ? `${installmentsPaid} of ${installmentsTotal} paid`
        : remainingPayments !== null
          ? `${remainingPayments} remaining`
          : null
  const scheduleValue = metadataValue(item, 'schedule')
  const schedule =
    scheduleValue && typeof scheduleValue === 'object' && !Array.isArray(scheduleValue)
      ? (scheduleValue as Record<string, unknown>)
      : {}

  return {
    account: accountIdentityFromEvidence(item),
    autoPost: metadataBoolean(item, 'auto_post'),
    scheduleEffectiveFrom:
      typeof schedule.effective_from === 'string' ? schedule.effective_from : null,
    category: metadataString(item, 'category'),
    currency,
    dueDate: metadataString(item, 'due_date'),
    feePerPeriod: evidenceAmountDisplay(item, 'fee_per_period'),
    frequency: metadataString(item, 'frequency'),
    originalAmount: evidenceAmountDisplay(item, 'original_amount'),
    progress,
    sourceType: metadataString(item, 'source_type'),
    sourceStatus: metadataString(item, 'source_status'),
    sourceUrl: metadataString(item, 'source_url'),
    status,
    tags: metadataStrings(item, 'tags'),
    totalAmount: evidenceAmountDisplay(item, 'total_amount'),
  }
}

type PaymentObligationSnapshot = ReturnType<typeof paymentObligationSnapshot>

const PaymentScheduleRows = ({ snapshot }: { snapshot: PaymentObligationSnapshot }) => (
  <>
    {snapshot.dueDate ? (
      <DetailPropertyRow
        label="Due date"
        icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        {formatTransactionEvidenceDate(snapshot.dueDate)}
      </DetailPropertyRow>
    ) : null}
    {snapshot.account ? (
      <DetailPropertyRow
        label="Account"
        icon={<HugeiconsIcon icon={WalletCardsIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <EvidenceAccountPill account={snapshot.account} />
      </DetailPropertyRow>
    ) : null}
    {snapshot.frequency ? (
      <DetailPropertyRow
        label="Cadence"
        icon={<HugeiconsIcon icon={RepeatIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        {humanizeMetadataValue(snapshot.frequency)}
      </DetailPropertyRow>
    ) : null}
    {snapshot.scheduleEffectiveFrom ? (
      <DetailPropertyRow
        label="Rule effective"
        icon={<HugeiconsIcon icon={CalendarCheckIn01Icon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        {formatTransactionEvidenceDate(snapshot.scheduleEffectiveFrom)}
      </DetailPropertyRow>
    ) : null}
    {snapshot.progress ? (
      <DetailPropertyRow
        label="Progress"
        icon={<HugeiconsIcon icon={CreditCardIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <span className="tabular-nums">{snapshot.progress}</span>
      </DetailPropertyRow>
    ) : null}
  </>
)

const InstallmentFinancialRows = ({ snapshot }: { snapshot: PaymentObligationSnapshot }) => (
  <>
    {snapshot.totalAmount !== null && snapshot.currency ? (
      <DetailPropertyRow
        label="Total"
        icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <MoneyDisplayParts value={snapshot.totalAmount} />
      </DetailPropertyRow>
    ) : null}
    {snapshot.originalAmount !== null && snapshot.currency ? (
      <DetailPropertyRow
        label="Principal"
        icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <MoneyDisplayParts value={snapshot.originalAmount} />
      </DetailPropertyRow>
    ) : null}
    {snapshot.feePerPeriod !== null && snapshot.currency ? (
      <DetailPropertyRow
        label="Fee per payment"
        icon={<HugeiconsIcon icon={CalculatorIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <MoneyDisplayParts value={snapshot.feePerPeriod} />
      </DetailPropertyRow>
    ) : null}
  </>
)

const PaymentClassificationRows = ({
  snapshot,
  showSourceType,
}: {
  snapshot: PaymentObligationSnapshot
  showSourceType: boolean
}) => (
  <>
    {snapshot.category ? (
      <DetailPropertyRow
        label="Category"
        icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <MetaStaticPill
          testId="citation-payment-category"
          label={snapshot.category}
          leading={<CategoryTreeMarker color={defaultColorForName(snapshot.category)} />}
          className={EVIDENCE_DETAIL_PILL_CLASS}
        />
      </DetailPropertyRow>
    ) : null}
    {snapshot.tags.length > 0 ? (
      <DetailPropertyRow
        label="Tags"
        icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <span className="flex flex-wrap gap-1">
          {snapshot.tags.map((tag) => (
            <MetaStaticPill
              key={tag}
              testId="citation-payment-tag"
              label={humanizeMetadataValue(tag)}
              className={EVIDENCE_DETAIL_PILL_CLASS}
            />
          ))}
        </span>
      </DetailPropertyRow>
    ) : null}
    {snapshot.status ? (
      <DetailPropertyRow
        label="Payment status"
        icon={<HugeiconsIcon icon={SecurityCheckIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <MetaStaticPill
          testId="citation-payment-status"
          label={humanizeMetadataValue(snapshot.status)}
          className={EVIDENCE_DETAIL_PILL_CLASS}
        />
      </DetailPropertyRow>
    ) : null}
    {snapshot.sourceStatus ? (
      <DetailPropertyRow
        label="Source status"
        icon={<HugeiconsIcon icon={SecurityCheckIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <MetaStaticPill
          testId="citation-payment-source-status"
          label={humanizeMetadataValue(snapshot.sourceStatus)}
          className={EVIDENCE_DETAIL_PILL_CLASS}
        />
      </DetailPropertyRow>
    ) : null}
    {snapshot.autoPost !== null ? (
      <DetailPropertyRow
        label="Posting"
        icon={<HugeiconsIcon icon={RepeatIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        {snapshot.autoPost ? 'Automatic' : 'Manual'}
      </DetailPropertyRow>
    ) : null}
    {showSourceType && snapshot.sourceType ? (
      <DetailPropertyRow
        label="Source"
        icon={<HugeiconsIcon icon={CreditCardIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        {humanizeMetadataValue(snapshot.sourceType)}
      </DetailPropertyRow>
    ) : null}
    {snapshot.sourceUrl ? (
      <DetailPropertyRow
        label="Source URL"
        icon={<HugeiconsIcon icon={Link01Icon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <span className="block truncate text-secondary-text" title={snapshot.sourceUrl}>
          {snapshot.sourceUrl}
        </span>
      </DetailPropertyRow>
    ) : null}
  </>
)

const PaymentObligationEvidenceDetails = ({
  item,
  kind,
}: {
  item: EvidenceItem
  kind: 'subscription' | 'installment' | 'payment'
}) => {
  const snapshot = paymentObligationSnapshot(item)

  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Amount"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceOptionValue item={item} />
        </DetailPropertyRow>
        <PaymentScheduleRows snapshot={snapshot} />
        {kind === 'installment' ? <InstallmentFinancialRows snapshot={snapshot} /> : null}
        <PaymentClassificationRows snapshot={snapshot} showSourceType={kind === 'payment'} />
      </dl>
    </div>
  )
}

const CalculationEvidenceDetails = ({
  item,
  context,
}: {
  item: EvidenceItem
  context: RenderContext
}) => {
  const formula = formulaForEvidence(item, context)
  const period = evidencePeriodLabel(item)
  const inputs = (formula?.input_evidence_ids ?? []).flatMap((evidenceId) => {
    const evidence = context.evidenceById.get(evidenceId)
    return evidence ? [evidence] : []
  })
  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Result"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceOptionValue item={item} />
        </DetailPropertyRow>
        {formula ? (
          <DetailPropertyRow
            label="Expression"
            icon={<HugeiconsIcon icon={SourceCodeIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <code className="break-all font-mono text-[11px] text-strong">
              {formula.kind === 'date_bucket'
                ? `date_bucket(source_date, ${formula.unit})`
                : formula.kind === 'period_equivalent'
                  ? `period_equivalent(source_rate, ${formula.per_unit})`
                  : formula.kind === 'domain_function'
                    ? formula.output_path
                    : formula.kind === 'literal_extremum'
                      ? `${formula.operation}(source_values)`
                      : formula.kind === 'distinct_value'
                        ? 'DISTINCT(source_values)'
                        : formula.expression}
            </code>
          </DetailPropertyRow>
        ) : null}
        {period ? (
          <DetailPropertyRow
            label="Period"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {period}
          </DetailPropertyRow>
        ) : null}
        <MethodPropertyRows item={item} excludeLabels={period ? ['Period'] : []} />
      </dl>
      {inputs.length > 0 ? (
        <ReviewDetailSection
          id={`citation-calculation-inputs-${item.evidence_id}`}
          title="Inputs"
          className="mt-3"
        >
          <div className="space-y-0.5">
            {inputs.map((input) => (
              <div
                key={input.evidence_id}
                className="flex min-h-[30px] items-center justify-between gap-3 text-[12px]"
              >
                <span className="min-w-0 truncate text-secondary-text">{input.label}</span>
                <span className="shrink-0 tabular-nums text-foreground">
                  {evidenceDisplayValue(input)}
                </span>
              </div>
            ))}
          </div>
        </ReviewDetailSection>
      ) : null}
    </div>
  )
}

const AggregateEvidenceDetails = ({ item }: { item: EvidenceItem }) => {
  const period = evidencePeriodLabel(item)
  const category =
    metadataString(item, 'budget_scope_name') ??
    metadataString(item, 'category') ??
    categoryEvidenceLabel(item)
  const filter =
    metadataString(item, 'match_query') ??
    metadataString(item, 'categories') ??
    metadataString(item, 'group_by')
  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Value"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceOptionValue item={item} />
        </DetailPropertyRow>
        {period ? (
          <DetailPropertyRow
            label="Period"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {period}
          </DetailPropertyRow>
        ) : null}
        {category ? (
          <DetailPropertyRow
            label="Category"
            icon={<HugeiconsIcon icon={HashtagIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <MetaStaticPill
              testId="citation-aggregate-category"
              label={category}
              leading={<CategoryTreeMarker color={defaultColorForName(category)} />}
              className={EVIDENCE_DETAIL_PILL_CLASS}
            />
          </DetailPropertyRow>
        ) : null}
        {filter ? (
          <DetailPropertyRow
            label="Filter"
            icon={<HugeiconsIcon icon={FilterMailIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <span className="text-secondary-text">{filter}</span>
          </DetailPropertyRow>
        ) : null}
        <MethodPropertyRows item={item} excludeLabels={period ? ['Period'] : []} />
      </dl>
    </div>
  )
}

const ExternalEvidenceDetails = ({
  item,
  context,
}: {
  item: EvidenceItem
  context: RenderContext
}) => {
  const source = sourceForEvidence(item, context)
  const url = metadataString(item, 'url') ?? source?.uri ?? null
  const capturedAt = item.captured_at ?? source?.captured_at ?? null
  if (item.source === 'web') {
    return url && /^https?:\/\//i.test(url) ? (
      <ChatSourceLink
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        className="block break-all text-[13px] font-normal leading-[18px] text-secondary-text hover:underline"
      >
        {url}
      </ChatSourceLink>
    ) : (
      <span className="text-[13px] font-normal leading-[18px] text-secondary-text">
        Source URL unavailable
      </span>
    )
  }
  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Value"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceOptionValue item={item} />
        </DetailPropertyRow>
        {source?.title ? (
          <DetailPropertyRow
            label="Source"
            icon={<HugeiconsIcon icon={Globe02Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {source.title}
          </DetailPropertyRow>
        ) : null}
        {capturedAt ? (
          <DetailPropertyRow
            label="Captured"
            icon={<HugeiconsIcon icon={Calendar03Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {formatTransactionEvidenceDate(capturedAt.slice(0, 10))}
          </DetailPropertyRow>
        ) : null}
        {url ? (
          <DetailPropertyRow
            label="URL"
            icon={<HugeiconsIcon icon={Link01Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <span className="block truncate text-secondary-text" title={url}>
              {url}
            </span>
          </DetailPropertyRow>
        ) : null}
      </dl>
    </div>
  )
}

const QuoteEvidenceDetails = ({
  item,
  context,
}: {
  item: EvidenceItem
  context: RenderContext
}) => {
  const source = sourceForEvidence(item, context)
  const textSpan = textSpanForEvidence(item, context)
  return (
    <div>
      {textSpan?.kind === 'text' ? (
        <blockquote className="mb-1 rounded-[10px] bg-surface-soft px-3 py-2 text-[12px] leading-[18px] text-strong">
          {textSpan.quote}
        </blockquote>
      ) : (
        <p className="mb-2 text-[12px] leading-[18px] text-strong">
          {evidenceDisplayValue(item)}
        </p>
      )}
      <dl>
        {source?.title ? (
          <DetailPropertyRow
            label="Source"
            icon={<HugeiconsIcon icon={File01Icon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            {source.title}
          </DetailPropertyRow>
        ) : null}
        {textSpan?.kind === 'text' ? (
          <DetailPropertyRow
            label="Range"
            icon={<HugeiconsIcon icon={SourceCodeIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            Source range {textSpan.start_byte}–{textSpan.end_byte}
          </DetailPropertyRow>
        ) : null}
      </dl>
    </div>
  )
}

const EvidenceDetails = ({
  item,
  context,
}: {
  item: EvidenceItem
  context: RenderContext
}) => {
  const kind = evidenceDetailKind(item, context)
  let details: ReactNode = null
  if (kind === 'transaction') details = <TransactionEvidenceDetails item={item} />
  if (kind === 'account') details = <AccountEvidenceDetails item={item} />
  if (kind === 'statement') details = <StatementEvidenceDetails item={item} />
  if (kind === 'subscription' || kind === 'installment' || kind === 'payment') {
    details = <PaymentObligationEvidenceDetails item={item} kind={kind} />
  }
  if (kind === 'calculation') {
    details = <CalculationEvidenceDetails item={item} context={context} />
  }
  if (kind === 'aggregate') details = <AggregateEvidenceDetails item={item} />
  if (kind === 'external') details = <ExternalEvidenceDetails item={item} context={context} />
  if (kind === 'quote') details = <QuoteEvidenceDetails item={item} context={context} />
  if (!details) return null

  return (
    <div data-evidence-details className="[&_[data-detail-property-row]]:py-1.5">
      {details}
    </div>
  )
}

const valueBindingChecked = (assessment: ClaimAssessment | undefined): boolean =>
  Boolean(
    assessment?.reason_codes.includes('VALUE_BINDINGS_CHECKED') &&
      assessment.reason_codes.every((code) =>
        ['VALUE_BINDINGS_CHECKED', 'SEMANTIC_CHECK_PENDING'].includes(code)
      )
  )

const VerifyingNumber = ({
  active,
  decorationClass,
  value,
}: {
  active: boolean
  decorationClass: string
  value: string
}) => {
  const shouldReduceMotion = useReducedMotion()
  const wasActiveRef = useRef(active)
  const [phase, setPhase] = useState<'idle' | 'running' | 'settling'>(active ? 'running' : 'idle')

  useEffect(() => {
    if (active) {
      setPhase('running')
      wasActiveRef.current = true
      return
    }
    if (!wasActiveRef.current) return

    wasActiveRef.current = false
    setPhase('settling')
    const timeout = window.setTimeout(() => setPhase('idle'), 560)
    return () => window.clearTimeout(timeout)
  }, [active])

  const visiblePhase = active ? 'running' : phase === 'running' ? 'settling' : phase
  const isRunning = visiblePhase === 'running'
  return (
    <span className="inline-grid whitespace-pre align-baseline">
      <span
        aria-hidden={visiblePhase === 'idle' ? undefined : true}
        className={cn(
          'col-start-1 row-start-1 underline decoration-1 decoration-dotted underline-offset-2',
          decorationClass,
          visiblePhase === 'running'
            ? 'invisible'
            : visiblePhase === 'settling'
              ? 'text-transparent'
              : undefined
        )}
      >
        {value}
      </span>
      {visiblePhase === 'idle' ? null : (
        <span
          aria-label={value}
          className="pointer-events-none col-start-1 row-start-1 inline-flex items-baseline whitespace-pre"
          data-verification-wave={visiblePhase}
        >
          {Array.from(value).map((character, index) => (
            <motion.span
              // Position is part of the visual sequence and is stable for this immutable value.
              key={`${index}-${character}`}
              aria-hidden="true"
              className={cn(
                'inline-block transition-[color,text-shadow] duration-500 ease-out',
                isRunning
                  ? 'text-amber-ink [text-shadow:0_0_7px_rgb(245_158_11_/_0.42)]'
                  : 'text-inherit [text-shadow:none]'
              )}
              initial={false}
              animate={
                !isRunning
                  ? { opacity: 1, scale: 1, y: 0 }
                  : shouldReduceMotion
                    ? { opacity: [0.62, 1, 0.62] }
                    : {
                        opacity: [0.46, 1, 0.58],
                        scale: [1, 1.03, 1],
                        y: [0, -2, 0],
                      }
              }
              transition={
                isRunning
                  ? {
                      delay: (index * POST_HOC_VERIFICATION_CHARACTER_STAGGER_MS) / 1000,
                      duration: POST_HOC_VERIFICATION_WAVE_DURATION_MS / 1000,
                      ease: [0.45, 0, 0.25, 1],
                      repeat: POST_HOC_VERIFICATION_WAVE_CYCLES - 1,
                      repeatDelay: POST_HOC_VERIFICATION_WAVE_REPEAT_DELAY_MS / 1000,
                    }
                  : {
                      delay: index * 0.012,
                      duration: 0.46,
                      ease: [0.23, 1, 0.32, 1],
                    }
              }
            >
              {character === ' ' ? '\u00a0' : character}
            </motion.span>
          ))}
        </span>
      )}
    </span>
  )
}

const EvidenceInspector = ({
  evidence,
  context,
  sentence,
  title,
  claimIds,
}: {
  evidence: EvidenceItem[]
  context: RenderContext
  sentence: string
  title: string
  claimIds?: readonly string[]
}) => {
  const sentenceNeedsMask = sentence.length > 96
  const [selectedDetail, setSelectedDetail] = useState<{
    evidence: EvidenceItem
    anchorElement: HTMLButtonElement
  } | null>(null)
  const selectedDetailEvidence = selectedDetail?.evidence ?? null
  return (
    <section aria-label={title} className="relative">
      <div
        className={cn(
          '[&_p]:text-[11px] [&_p]:leading-[17px]',
          sentenceNeedsMask &&
            'mb-1 max-h-16 overflow-y-auto pb-2 pt-1 pr-1 [scrollbar-width:none] [mask-image:linear-gradient(to_bottom,transparent_0,#000_7px,#000_calc(100%_-_9px),transparent_100%)] [-webkit-mask-image:linear-gradient(to_bottom,transparent_0,#000_7px,#000_calc(100%_-_9px),transparent_100%)] [&::-webkit-scrollbar]:hidden'
        )}
      >
        <VestrySelectionMenuLabel>{sentence}</VestrySelectionMenuLabel>
      </div>
      <div className="-mx-2 max-h-[min(30rem,62vh)] overflow-y-auto px-2">
        {evidence.map((item) => {
          const verifiedConfidence = context.verifiedConfidenceByEvidenceId.get(item.evidence_id)
          const wasPostHocChecked = context.postHocCheckedEvidenceIds.has(item.evidence_id)
          const hasDetails = evidenceDetailKind(item, context) !== null
          const assessments = context.attribution.edges
            .filter(
              (edge) =>
                (!claimIds || claimIds.includes(edge.claim_id)) &&
                edge.bindings.some((binding) => binding.evidence_id === item.evidence_id)
            )
            .flatMap((edge) => {
              const assessment = context.assessmentByClaimId.get(edge.claim_id)
              return assessment ? [assessment] : []
            })
          const assessedConfidence = assessments.length
            ? Math.min(...assessments.map((assessment) => assessment.confidence))
            : undefined
          const sourceValueConfidence =
            item.metadata.confidence_basis === 'source_value_match' ||
            item.metadata.confidence_basis === 'source_calculation_match'
              ? item.confidence
              : undefined
          const itemConfidence =
            verifiedConfidence ?? sourceValueConfidence ?? assessedConfidence ?? item.confidence
          const itemConfidencePercent =
            itemConfidence == null ? null : Math.round(itemConfidence * 100)
          const hasUncheckedInterpretation = assessments.some((assessment) =>
            assessment.reason_codes.includes('SEMANTIC_CHECK_PENDING')
          )
          const confidenceSource =
            verifiedConfidence !== undefined
              ? 'Verified'
              : wasPostHocChecked
                ? 'Post-hoc checked; generated confidence preserved'
                : 'Generated'
          const confidenceLabel =
            itemConfidencePercent === null
              ? 'Source confidence not provided'
              : sourceValueConfidence != null && verifiedConfidence === undefined
                ? `${item.metadata.confidence_basis === 'source_calculation_match' ? 'Source calculation match' : 'Source value match'}: ${itemConfidencePercent}%`
                : `${confidenceSource} confidence: ${itemConfidencePercent}%`
          return (
            <VestrySelectionMenuOption
              key={item.evidence_id}
              icon={
                wasPostHocChecked ? (
                  <PostHocConfidenceShield
                    label={confidenceLabel}
                    title={
                      hasUncheckedInterpretation
                        ? `${confidenceLabel}. Interpretation has not been checked.`
                        : confidenceLabel
                    }
                  />
                ) : itemConfidence == null || itemConfidencePercent === null ? (
                  <span title={confidenceLabel} aria-label={confidenceLabel}>
                    —
                  </span>
                ) : (
                  <ConfidenceMeter
                    level={confidenceLevel(itemConfidence)}
                    percent={itemConfidencePercent}
                    showPercent={false}
                    title={
                      hasUncheckedInterpretation
                        ? `${confidenceLabel}. Interpretation has not been checked.`
                        : confidenceLabel
                    }
                    aria-label={`Confidence: ${itemConfidencePercent}%`}
                  />
                )
              }
              label={
                item.source === 'web' ? (
                  metadataString(item, 'url') ??
                  sourceForEvidence(item, context)?.uri ??
                  'Source URL unavailable'
                ) : (
                  <EvidenceOptionLabel item={item} />
                )
              }
              value={item.source === 'web' ? undefined : <EvidenceOptionValue item={item} />}
              selected={false}
              active={selectedDetailEvidence?.evidence_id === item.evidence_id}
              showCheck={false}
              onSelect={(event) => {
                const anchorElement = event.currentTarget
                context.onEvidenceSelect?.(item.evidence_id)
                setSelectedDetail((current) =>
                  hasDetails && current?.evidence.evidence_id !== item.evidence_id
                    ? { evidence: item, anchorElement }
                    : null
                )
              }}
            />
          )
        })}
      </div>
      {selectedDetail ? (
        <VestrySelectionMenuCascade
          side="right"
          style={{ top: 0 }}
          anchorElement={selectedDetail.anchorElement}
          className="w-[300px] px-3 pb-1 pt-1"
          aria-label={`${
            EVIDENCE_DETAIL_TYPE_LABEL[
              evidenceDetailKind(selectedDetail.evidence, context) ?? 'quote'
            ] ?? 'Evidence'
          } details for ${
            metadataString(selectedDetail.evidence, 'transaction_description') ??
            evidenceDisplayLabel(selectedDetail.evidence)
          }`}
        >
          <EvidenceDetails item={selectedDetail.evidence} context={context} />
        </VestrySelectionMenuCascade>
      ) : null}
    </section>
  )
}

function imageAttachment(item: EvidenceItem): ChatFileAttachment | undefined {
  const file = item.metadata.image_attachment as Partial<ChatFileAttachment> | undefined
  if (item.source === 'document' && item.tool_name === 'image_input' &&
      file?.mediaType?.startsWith('image/') && file.contentHref?.startsWith('/agents/sessions/')) {
    return file as ChatFileAttachment
  }
}

const usesSourcePill = (evidence: EvidenceItem[]): boolean =>
  evidence.length > 0 && evidence.every((item) => item.source === 'web' || metadataString(item, 'plugin') === 'gmail' || !!imageAttachment(item))

const SourceCitation = ({ evidence, context, sentence, edgeIds }: {
  edgeIds: readonly string[]
  evidence: EvidenceItem[]
  context: RenderContext
  sentence: string
}) => {
  const [index, setIndex] = useState(0)
  const entries = evidence.map((item) => {
    const source = sourceForEvidence(item, context)
    const rawUrl = metadataString(item, 'url') ?? source?.uri
    let url: URL | null = null
    try {
      const parsed = new URL(rawUrl ?? '')
      if (parsed.protocol === 'https:' || parsed.protocol === 'http:') url = parsed
    } catch { /* Sources without a public URL remain inspectable. */ }
    const image = imageAttachment(item)
    return {
      item, url, image, key: image?.contentHref ?? url?.href ?? item.evidence_id,
      host: image ? image.name : (url ? pluginForSource(url.href)?.name : null) ?? url?.hostname.replace(/^www\./, '') ?? metadataString(item, 'publisher') ?? 'Source',
      title: metadataString(item, 'source_title') ?? (metadataString(item, 'plugin') === 'gmail' ? item.label : source?.title ?? item.label),
      publishedAt: webPublicationDate(item),
    }
  })
  const sources = entries.filter((entry, position, all) => all.findIndex((other) =>
    other.key === entry.key
  ) === position).map((entry) => ({
    ...entry,
    publishedAt: entry.publishedAt ?? entries.find((other) =>
      (other.key === entry.key)
      && other.publishedAt
    )?.publishedAt,
    excerpt: metadataString(entry.item, 'plugin') === 'gmail'
      ? gmailCitationPreview(entries
          .filter((other) => other.key === entry.key)
          .map((other) => other.item))
      : webCitationExcerpt(context.attribution, edgeIds, entries
          .filter((other) => other.key === entry.key)
          .map((other) => other.item)),
  }))
  const selected = sources[Math.min(index, sources.length - 1)]
  const first = sources[0]
  if (!selected || !first) return null
  let sourceKind = evidence.every(item => item.source === 'web') ? 'web sources' : 'plugin sources'
  if (sources.some(entry => entry.image)) sourceKind = sources.length === 1 ? 'source' : 'sources'
  const card = <>
    <span className="mb-2 flex items-center gap-2 text-[11px] leading-[17px] text-muted-foreground">
      <SourceFavicon attachment={!!selected.image} domain={selected.url?.hostname ?? ''} />
      {selected.host}
    </span>
    <span className="line-clamp-2 break-words text-[12px] font-normal leading-[18px] text-foreground">{selected.title}</span>
    {selected.excerpt && selected.excerpt !== selected.title ? (
      <span className="mt-1.5 line-clamp-3 whitespace-normal break-words text-[11px] leading-[17px] text-muted-foreground">{selected.excerpt.replace(/\s+/g, ' ').trim()}</span>
    ) : null}
    {selected.publishedAt ? (
      <span className="mt-2 block font-sans proportional-nums text-[12px] leading-[18px] text-muted-foreground">
        {/^\d{4}-\d{2}-\d{2}(?:T|$)/.test(selected.publishedAt)
          ? new Date(`${selected.publishedAt.slice(0, 10)}T00:00:00Z`).toLocaleDateString('en-US', {
              month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC',
            })
          : selected.publishedAt}
      </span>
    ) : null}
  </>
  return <Popover onOpenChange={(open) => { if (open) setIndex(0) }}>
    <PopoverTrigger asChild>
      <button type="button" aria-label={`Inspect ${sources.length} ${sourceKind}`}
        onClick={() => context.onEvidenceSelect?.(first.item.evidence_id)}
        className="mx-1 inline-flex max-w-[15rem] items-center gap-1 rounded-md bg-foreground/5 px-1.5 py-0.5 align-baseline font-mono text-[10px] font-normal leading-4 text-muted-foreground outline-none hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-subtle">
        <span className="flex shrink-0 -space-x-1" aria-hidden="true">
          {sources.slice(0, 3).map((source) => (
            <SourceFavicon
              key={source.key}
              attachment={!!source.image} domain={source.url?.hostname ?? ''}
              className="size-3 shrink-0 bg-background ring-1 ring-background [&_svg]:size-2.5"
            />
          ))}
        </span>
        <span className="truncate">{first.host}</span>
        {sources.length > 1 ? <span className="shrink-0 text-subtle">+{sources.length - 1}</span> : null}
      </button>
    </PopoverTrigger>
    <PopoverContent align="start" sideOffset={8}
      className="w-[min(26rem,calc(100vw-2rem))] overflow-hidden rounded-2xl border-border bg-popover p-0 text-[12px] font-normal leading-[18px] tracking-normal [font-family:var(--font-family-sans)] text-popover-foreground shadow-lg">
      <blockquote className="m-0 max-h-16 overflow-y-auto px-3 pt-2.5 pb-1 text-[11px] leading-[17px] text-muted-foreground [scrollbar-width:none] [mask-image:linear-gradient(to_bottom,transparent_0,#000_7px,#000_calc(100%_-_9px),transparent_100%)] [-webkit-mask-image:linear-gradient(to_bottom,transparent_0,#000_7px,#000_calc(100%_-_9px),transparent_100%)] [&::-webkit-scrollbar]:hidden">{sentence}</blockquote>
      {sources.length > 1 ? <div className="flex items-center gap-3 border-b border-border px-3 py-2 text-[12px] text-muted-foreground">
        <button type="button" aria-label="Previous source" disabled={index === 0} onClick={() => setIndex(index - 1)} className="rounded px-1 disabled:opacity-30 focus-visible:ring-2 focus-visible:ring-subtle">‹</button>
        <span aria-live="polite">{index + 1}/{sources.length}</span>
        <button type="button" aria-label="Next source" disabled={index >= sources.length - 1} onClick={() => setIndex(index + 1)} className="rounded px-1 disabled:opacity-30 focus-visible:ring-2 focus-visible:ring-subtle">›</button>
        <span className="ml-auto flex items-center gap-2">
          <span className="flex -space-x-1.5" aria-hidden="true">
            {sources.slice(0, 3).map((source) => <SourceFavicon key={source.key} attachment={!!source.image} domain={source.url?.hostname ?? ''} className="ring-2 ring-popover" />)}
          </span>
          <span>{sources.length} sources</span>
        </span>
      </div> : null}
      {selected.image || selected.url ? <ChatSourceLink href={selected.image?.contentHref ?? selected.url?.href} attachment={selected.image} target="_blank" rel="noreferrer" className="block p-3 outline-none hover:bg-foreground/5 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-subtle">{card}</ChatSourceLink> : <div className="p-3">{card}</div>}
    </PopoverContent>
  </Popover>
}

const EvidencePopover = ({
  children,
  evidence,
  context,
  sentence,
  label,
  title,
  triggerClassName,
  allowInitialOpen = true,
  claimIds,
}: {
  children: ReactNode
  evidence: EvidenceItem[]
  context: RenderContext
  sentence: string
  label: string
  title: string
  triggerClassName?: string
  allowInitialOpen?: boolean
  claimIds?: readonly string[]
}) => (
  <Popover
    defaultOpen={
      allowInitialOpen &&
      evidence.some((item) => item.evidence_id === context.initialOpenEvidenceId)
    }
  >
    <PopoverTrigger asChild>
      <button
        type="button"
        aria-label={label}
        className={cn(
          'rounded-[3px] outline-none focus-visible:ring-2 focus-visible:ring-subtle focus-visible:ring-offset-2',
          triggerClassName
        )}
        onClick={() => context.onEvidenceSelect?.(evidence[0]?.evidence_id ?? '')}
      >
        {children}
      </button>
    </PopoverTrigger>
    <VestrySelectionMenuContent
      aria-label={title}
      align="start"
      sideOffset={7}
      className="w-[min(26rem,calc(100vw-2rem))] overflow-visible"
    >
      <EvidenceInspector
        evidence={evidence}
        context={context}
        sentence={sentence}
        title={title}
        claimIds={claimIds}
      />
    </VestrySelectionMenuContent>
  </Popover>
)

export const LiveEvidenceInline = memo(function LiveEvidenceInline({
  kind,
  references,
  text,
}: {
  kind: 'fact' | 'value' | 'cite'
  references: MaterializedToolEvidence[]
  text?: string
}) {
  const evidence = useMemo(() => references.map((reference) => reference.item), [references])
  const context = useMemo<RenderContext>(
    () => ({
      attribution: {
        sources: [],
        evidence_spans: [],
        claims: [],
        sentence_spans: [],
        citation_groups: [],
        edges: [],
        formulas: [],
      },
      evidenceById: new Map(evidence.map((item) => [item.evidence_id, item])),
      displaySpans: new Map(),
      assessmentByClaimId: new Map(),
      verifiedConfidenceByEvidenceId: new Map(),
      postHocCheckedEvidenceIds: new Set(),
      postHocVerifiedEvidenceIds: new Set(),
      verifyingEvidenceIds: new Set(),
      postHocVerificationPending: false,
      artifactsById: new Map(),
    }),
    [evidence]
  )

  if (evidence.length === 0) return <>{text}</>
  const label = evidence.map((item) => evidenceDisplayLabel(item)).join(', ')
  if (kind === 'value' || kind === 'fact') {
    const item = evidence[0]
    // A known source is not yet a validated binding. Preserve the authored
    // quantity until the compiler checks its sign, unit and value; otherwise
    // a bad link can briefly flip an amount before finalization rejects it.
    // Reference-only markers have no authored value: both commentary and
    // answer previews resolve that slot from the canonical evidence display.
    return (
      <EvidencePopover
        evidence={[item]}
        context={context}
        sentence={label}
        label={`Inspect evidence for ${evidenceDisplayLabel(item)}`}
        title={`Evidence for ${evidenceDisplayLabel(item)}`}
        triggerClassName={cn(
          'inline rounded-sm tabular-nums underline decoration-1 decoration-dotted underline-offset-2 transition-colors',
          evidenceValueTextClass(undefined, false),
          evidenceValueDecorationClass(undefined)
        )}
        allowInitialOpen={false}
      >
        <span data-evidence-id={item.evidence_id} data-claim-status="pending">
          {kind === 'fact' ? `${item.label}: ${item.display_value}` : text ?? item.display_value}
        </span>
      </EvidencePopover>
    )
  }

  if (usesSourcePill(evidence)) {
    return <SourceCitation evidence={evidence} context={context} edgeIds={[]} sentence={label} />
  }

  return (
    <EvidencePopover
      evidence={evidence}
      context={context}
      sentence={label}
      label={`Inspect ${evidence.length} ${evidence.length === 1 ? 'evidence item' : 'evidence items'}`}
      title="Evidence for this statement"
      allowInitialOpen={false}
    >
      <sup className="ml-0 mr-[3px] inline-flex h-4 shrink-0 cursor-pointer items-center justify-center p-0 text-[10px] font-bold leading-none tabular-nums text-link">
        {evidence.length}
      </sup>
    </EvidencePopover>
  )
})

type MarkdownNode = {
  type: string
  value?: string
  depth?: number
  ordered?: boolean | null
  start?: number | null
  lang?: string | null
  url?: string
  title?: string | null
  alt?: string | null
  data?: { hName?: string; hProperties?: Record<string, unknown> }
  spread?: boolean
  children?: MarkdownNode[]
  align?: Array<'left' | 'center' | 'right' | null>
  checked?: boolean | null
}

type PreviewBlock = { type: 'markdown'; node: MarkdownNode; definitions: MarkdownNode[] }


/** Preview Markdown is a display AST, never a provisional AnswerDocument. */
export const prepareEvidencePreview = (markdown: string): string =>
  markdown
    .replace(/\[([^\]\n]*)\]\(value:[^)\n]*$/i, '$1')
    .replace(/\[(?:fact|value|cite):[^\]\n]*$/i, '')

// Keep the parse cursor local to this mounted answer. Only committed snapshots
// can become the base for the next append (including a replacement/retraction).
function usePreviewMarkdown(markdown: string | null) {
  const previous = useRef<ParsedStreamingMarkdown>(undefined)
  const parsed = useMemo(() => markdown === null ? undefined
    : splitStreamingMarkdown(prepareEvidencePreview(markdown), previous.current), [markdown])
  useLayoutEffect(() => { previous.current = parsed }, [parsed])
  const blocks = useMemo(() => {
    const chunks = parsed ? [...parsed.completed, ...(parsed.pending ? [parsed.pending] : [])] : []
    const nodes = chunks.flatMap(chunk => chunk.tree.children) as unknown as MarkdownNode[]
    const isDefinition = (node: MarkdownNode) => node.type === 'definition' || node.type === 'footnoteDefinition'
    const definitions = nodes.filter(isDefinition)
    return nodes.filter(node => !isDefinition(node))
      .map((node): PreviewBlock => ({ type: 'markdown', node, definitions }))
  }, [parsed])
  return { blocks, documentScoped: parsed?.documentScoped === true }
}

type PreviewElementCache = WeakMap<MarkdownNode, { path: string; element: ReturnType<typeof jsx> }>

const valueAnnotationText = (node: MarkdownNode): string =>
  node.value ?? (node.children ?? []).map(valueAnnotationText).join('')

const renderPreviewText = (
  value: string,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>,
  path: string
): ReactNode => {
  const content: ReactNode[] = []
  let cursor = 0
  let ordinal = 0
  for (const match of value.matchAll(LIVE_EVIDENCE_MARKER)) {
    const start = match.index ?? 0
    if (start > cursor) {
      content.push(
        <Fragment key={`${path}.text.${ordinal}`}>{value.slice(cursor, start)}</Fragment>
      )
      ordinal += 1
    }
    const kind = match[1]?.toLowerCase()
    const references = resolveLiveEvidenceReferences(match[2] ?? '', evidenceByReference)
    content.push(
      kind === 'fact' || kind === 'value' || kind === 'cite' ? (
        references.length > 0 ? (
          <LiveEvidenceInline
            key={`${path}.evidence.${ordinal}`}
            kind={kind}
            references={references}
          />
        ) : null
      ) : (
        <Fragment key={`${path}.text.${ordinal}`}>{match[0]}</Fragment>
      )
    )
    ordinal += 1
    cursor = start + match[0].length
  }
  if (cursor < value.length) {
    content.push(<Fragment key={`${path}.text.${ordinal}`}>{value.slice(cursor)}</Fragment>)
  }
  return content
}

// CommonMark/GFM inline conversion belongs to the maintained mdast/hast
// libraries. Only Vestry's evidence and math nodes have custom handlers.
const renderPreviewInlines = (
  nodes: MarkdownNode[],
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>,
  path: string,
  blocks?: PreviewBlock[],
  cache?: PreviewElementCache
): ReactNode => {
  const elementsByPath = new Map<string, ReturnType<typeof jsx>>()
  const nodesByPath = new Map<string, MarkdownNode>()
  const annotate = (node: MarkdownNode, structuralPath: string, independent: boolean): MarkdownNode => {
    const hProperties = { 'data-answer-structural-path': structuralPath }
    if (cache && independent && ['paragraph', 'heading', 'list', 'blockquote', 'table', 'tableRow'].includes(node.type)) {
      const hit = cache.get(node)
      if (hit?.path === structuralPath) {
        elementsByPath.set(structuralPath, hit.element)
        return { type: 'cachedPreview', data: { hName: 'vestry-cached', hProperties } }
      }
      nodesByPath.set(structuralPath, node)
    }
    return {
      ...node,
      ...(node.type === 'list' || node.type === 'listItem' ? { spread: true } : {}),
      data: { hProperties },
      children: node.children?.map((child, index) => annotate(child,
        node.type === 'list' ? `${structuralPath}.item.${index}` : `${structuralPath}.block.${index}`,
        node.type === 'table')),
    }
  }
  const hast = toHast({ type: 'root', children: blocks ? [...blocks.map((block, index) => annotate(block.node, `${path}.block.${index}`, true)), ...(blocks[0]?.definitions ?? [])] : [{ type: 'paragraph', children: nodes }] } as MdastRoot, {
    handlers: {
      link: (state, node) => node.url.toLowerCase().startsWith('value:')
        ? { type: 'element', tagName: 'vestry-value', properties: { reference: node.url.slice(6), value: valueAnnotationText(node) }, children: [] }
        : { type: 'element', tagName: 'a', properties: { href: node.url, title: node.title }, children: state.all(node) },
      text: (_state, node) => ({ type: 'element', tagName: 'vestry-text', properties: { value: node.value }, children: [] }),
      math: (_state, node) => ({ type: 'element', tagName: 'vestry-display-math', properties: { value: node.value }, children: [] }),
      inlineMath: (_state, node) => ({ type: 'element', tagName: 'vestry-math', properties: { value: node.value }, children: [] }),
    },
  })
  if (!blocks && hast.type === 'root' && hast.children[0]?.type === 'element') {
    hast.children = hast.children[0].children
  }
  const classes: Record<string, string> = {
    p: answerPresentation.paragraph, h1: answerPresentation.heading1, h2: answerPresentation.heading2,
    h3: answerPresentation.heading3, h4: answerPresentation.heading4, h5: answerPresentation.heading4, h6: answerPresentation.heading4,
    pre: answerPresentation.codeBlock, blockquote: answerPresentation.blockquote, hr: answerPresentation.thematicBreak,
    ul: `${answerPresentation.list} list-disc`, ol: `${answerPresentation.list} list-decimal`, li: answerPresentation.listItem,
    th: answerPresentation.tableHeadCell, td: answerPresentation.tableBodyCell,
  }
  const decorate = (node: typeof hast, top = false) => {
    if (node.type === 'element') {
      if (classes[node.tagName]) node.properties.className = classes[node.tagName]
      if (top && !blocks) node.properties['data-answer-structural-path'] = path
    }
    if ('children' in node) {
      if (node.type === 'root' || (node.type === 'element' && ['ul', 'ol', 'li', 'blockquote', 'table', 'thead', 'tbody', 'tr'].includes(node.tagName))) {
        node.children = node.children.filter((child) => child.type !== 'text' || child.value.trim() !== '')
      }
      for (const child of node.children) decorate(child as typeof hast, node.type === 'root')
    }
  }
  decorate(hast)
  const renderElement: typeof jsx = (type, rawProps, key) => {
    let props = rawProps as { value: string; reference: string; children: ReactNode; alt: string; href?: string; target?: string; rel?: string; className?: string; 'data-answer-structural-path'?: string }
    const tag = typeof type === 'string' ? String(type) : null
    const stableKey = props['data-answer-structural-path'] ?? key
    if (tag === 'vestry-value') {
      return (
        <LiveEvidenceInline
          key={stableKey}
          kind="value"
          text={props.value}
          references={resolveLiveEvidenceReferences(props.reference, evidenceByReference)}
        />
      )
    }
    if (tag === 'vestry-text') return <Fragment key={stableKey}>{renderPreviewText(props.value, evidenceByReference, path)}</Fragment>
    if (tag === 'vestry-math' || tag === 'vestry-display-math') return <MathMarkup key={stableKey} value={props.value} displayMode={tag === 'vestry-display-math'} />
    if (tag === 'table') return <div key={stableKey} className={answerPresentation.tableViewport}><VestryDataTable stickyChatHeader className={answerPresentation.table}>{props.children}</VestryDataTable></div>
    if (tag === 'img') return <Fragment key={stableKey}>{props.alt}</Fragment>
    if (tag === 'a') {
      if (!props.href || !isSafeHref(props.href)) return <Fragment key={stableKey}>{props.children}</Fragment>
      props = { ...props, className: answerPresentation.link, target: props.href.startsWith('http') ? '_blank' : undefined, rel: props.href.startsWith('http') ? 'noreferrer' : undefined }
    }
    if (tag === 'strong') props = { ...props, className: 'font-semibold text-foreground' }
    if (tag === 'code' && !props.className) props = { ...props, className: answerPresentation.inlineCode }
    return jsx(type, props, stableKey)
  }
  const create: typeof jsx = (type, props, key) => {
    const path = (props as { 'data-answer-structural-path'?: string })['data-answer-structural-path']
    if (path && String(type) === 'vestry-cached') return elementsByPath.get(path)!
    const element = renderElement(type, props, key)
    if (path) {
      const node = nodesByPath.get(path)
      if (node) cache?.set(node, { path, element })
    }
    return element
  }
  return toJsxRuntime(hast, { Fragment, jsx: create, jsxs: create })
}

const PreviewInlineSequence = ({
  inlines,
  liveEvidence,
  path,
}: {
  inlines: MarkdownNode[]
  liveEvidence: MaterializedToolEvidence[]
  path: string
}) => {
  const evidenceByReference = useMemo(
    () => createLiveEvidenceIndex(liveEvidence),
    [liveEvidence]
  )
  return (
    <>
      {renderPreviewInlines(inlines, evidenceByReference, path)}
    </>
  )
}

/** Inline tool copy uses the same Markdown/evidence path as answer previews. */
export const EvidenceMarkdownInline = ({
  markdown,
  liveEvidence = [],
}: {
  markdown: string
  liveEvidence?: MaterializedToolEvidence[]
}) => {
  const inlines = useMemo(() => {
    const root = answerMarkdownParser.parse(prepareEvidencePreview(markdown)) as unknown as MarkdownNode
    return (root.children ?? []).flatMap((node) =>
      node.type === 'paragraph' ? node.children ?? [] : [node]
    )
  }, [markdown])
  return <PreviewInlineSequence inlines={inlines} liveEvidence={liveEvidence} path="tool-copy" />
}

type RevealState = {
  itemId: string
  target: string
  revealedChars: number
  animate: boolean
}

type RevealDescriptor = Pick<AttributedAnswerSource, 'itemId' | 'revealOrigin' | 'kind'> & {
  target: string
}

type RevealBudget = { remaining: number }

const previewEvidenceIndex = createLiveEvidenceIndex

const previewTextVisibleValue = (
  value: string,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>
): string => {
  let visible = ''
  let cursor = 0
  for (const match of value.matchAll(LIVE_EVIDENCE_MARKER)) {
    const start = match.index ?? 0
    visible += value.slice(cursor, start)
    const references = resolveLiveEvidenceReferences(match[2] ?? '', evidenceByReference)
    visible += references.length === 0 ? '' : match[1]?.toLowerCase() === 'fact'
      ? `${references[0].item.label}: ${references[0].item.display_value}` : match[1]?.toLowerCase() === 'value'
      ? references[0].item.display_value : String(references.length)
    cursor = start + match[0].length
  }
  return visible + value.slice(cursor)
}

const previewInlineVisibleText = (
  node: MarkdownNode,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>
): string => {
  if (node.type === 'link' && node.url?.toLowerCase().startsWith('value:')) {
    return valueAnnotationText(node)
  }
  if (node.type === 'text') {
    return previewTextVisibleValue(node.value ?? '', evidenceByReference)
  }
  if (node.type === 'inlineCode' || node.type === 'inlineMath' || node.type === 'code' || node.type === 'math') return node.value ?? ''
  if (node.type === 'image') return node.alt ?? ''
  if (node.type === 'break') return ''
  return (node.children ?? [])
    .map((child) => previewInlineVisibleText(child, evidenceByReference))
    .join('')
}

const previewBlockVisibleText = (
  block: PreviewBlock,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>
): string => previewInlineVisibleText(block.node, evidenceByReference)

const previewVisibleText = (
  blocks: PreviewBlock[],
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>
): string => {
  return blocks.map((block) => previewBlockVisibleText(block, evidenceByReference)).join('')
}

const canonicalInlineVisibleText = (
  inline: InlineNode,
  evidenceById: ReadonlyMap<string, EvidenceItem>,
  citationSizeById: ReadonlyMap<string, number>
): string => {
  if (inline.type === 'text' || inline.type === 'link') return inline.text
  if (inline.type === 'inline_math') return inline.value
  if (inline.type === 'soft_break') return ' '
  if (inline.type === 'hard_break') return ''
  if (inline.type === 'evidence_value') {
    return inline.display_value ?? evidenceDisplayValue(evidenceById.get(inline.evidence_id))
  }
  return String(citationSizeById.get(inline.citation_group_id) ?? 0)
}

const canonicalBlockVisibleText = (
  block: AnswerBlock,
  evidenceById: ReadonlyMap<string, EvidenceItem>,
  citationSizeById: ReadonlyMap<string, number>
): string => {
  if (block.type === 'paragraph' || block.type === 'heading' || block.type === 'notice') {
    return block.inlines
      .map((inline) => canonicalInlineVisibleText(inline, evidenceById, citationSizeById))
      .join('')
  }
  if (block.type === 'code_block' || block.type === 'math_block') return block.value
  if (block.type === 'blockquote') {
    return block.blocks
      .map((child) => canonicalBlockVisibleText(child, evidenceById, citationSizeById))
      .join('')
  }
  if (block.type === 'list') {
    return block.items
      .flatMap((item) => item.blocks)
      .map((child) => canonicalBlockVisibleText(child, evidenceById, citationSizeById))
      .join('')
  }
  if (block.type === 'table') {
    return [...block.header, ...block.rows.flat()]
      .flatMap((cell) => cell.inlines)
      .map((inline) => canonicalInlineVisibleText(inline, evidenceById, citationSizeById))
      .join('')
  }
  return ''
}

const canonicalCitationEvidenceIds = (
  attribution: Pick<AttributionGraphSnapshot, 'edges'>,
  group: AttributionGraphSnapshot['citation_groups'][number]
): string[] =>
  Array.from(
    new Set(
      group.edge_ids.flatMap((edgeId) => {
        const edge = attribution.edges.find((candidate) => candidate.edge_id === edgeId)
        if (!edge) throw new ProtocolViolation(`Unknown citation edge "${edgeId}"`)
        return edge.bindings.map((binding) => binding.evidence_id)
      })
    )
  )

const canonicalCitationEvidenceCount = (
  attribution: Pick<AttributionGraphSnapshot, 'edges'>,
  group: AttributionGraphSnapshot['citation_groups'][number]
): number => canonicalCitationEvidenceIds(attribution, group).length

const canonicalCitationSizes = (attribution: Pick<AttributionGraphSnapshot, 'edges' | 'citation_groups'>) =>
  new Map(
    attribution.citation_groups.map(
      (group) =>
        [group.citation_group_id, canonicalCitationEvidenceCount(attribution, group)] as const
    )
  )

const canonicalVisibleText = (
  document: Pick<AnswerDocument, 'blocks'>,
  attribution: Pick<AttributionGraphSnapshot, 'evidence' | 'edges' | 'citation_groups'>
): string => {
  const evidenceById = new Map(
    attribution.evidence.map((item) => [item.evidence_id, item] as const)
  )
  const citationSizeById = canonicalCitationSizes(attribution)
  return document.blocks
    .map((block) => canonicalBlockVisibleText(block, evidenceById, citationSizeById))
    .join('')
}

const takeVisible = (value: string, budget: RevealBudget): string => {
  if (budget.remaining <= 0 || value.length === 0) return ''
  const taken = value.slice(0, budget.remaining)
  budget.remaining -= taken.length
  return taken
}

const clipPreviewText = (
  value: string,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>,
  budget: RevealBudget
): string => {
  let clipped = ''
  let cursor = 0
  for (const match of value.matchAll(LIVE_EVIDENCE_MARKER)) {
    const start = match.index ?? 0
    clipped += takeVisible(value.slice(cursor, start), budget)
    if (budget.remaining <= 0) return clipped
    const references = (match[2] ?? '').split(',').flatMap((reference) => {
      const evidence = evidenceByReference.get(reference.trim())
      return evidence ? [evidence] : []
    })
    const visible = references.length === 0 ? '' : match[1]?.toLowerCase() === 'fact'
      ? `${references[0].item.label}: ${references[0].item.display_value}` : match[1]?.toLowerCase() === 'value'
      ? references[0].item.display_value : String(references.length)
    if (visible.length <= budget.remaining) {
      clipped += match[0]
      budget.remaining -= visible.length
    } else {
      clipped += takeVisible(visible, budget)
      return clipped
    }
    cursor = start + match[0].length
  }
  return clipped + takeVisible(value.slice(cursor), budget)
}

type PreviewClipCache = WeakMap<MarkdownNode, { consumed: number; clipped: MarkdownNode | null }>

const clipPreviewInline = (
  node: MarkdownNode,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>,
  budget: RevealBudget,
  cache: PreviewClipCache
): MarkdownNode | null => {
  if (node.type === 'link' && node.url?.toLowerCase().startsWith('value:')) {
    const visible = previewInlineVisibleText(node, evidenceByReference)
    if (visible.length <= budget.remaining) {
      budget.remaining -= visible.length
      return node
    }
    const value = takeVisible(visible, budget)
    return value ? { type: 'text', value } : null
  }
  if (node.type === 'text') {
    const value = clipPreviewText(node.value ?? '', evidenceByReference, budget)
    return value ? value === node.value ? node : { ...node, value } : null
  }
  if (node.type === 'inlineCode' || node.type === 'inlineMath' || node.type === 'code' || node.type === 'math') {
    const value = takeVisible(node.value ?? '', budget)
    return value ? value === node.value ? node : { ...node, value } : null
  }
  if (node.type === 'image') {
    const alt = takeVisible(node.alt ?? '', budget)
    return alt ? alt === node.alt ? node : { ...node, alt } : null
  }
  if (node.type === 'break') return budget.remaining > 0 ? node : null
  const hit = cache.get(node)
  const before = budget.remaining
  if (hit && before > hit.consumed) {
    budget.remaining -= hit.consumed
    return hit.clipped
  }
  const children = (node.children ?? []).flatMap((child) => {
    const clipped = clipPreviewInline(child, evidenceByReference, budget, cache)
    return clipped ? [clipped] : []
  })
  const clipped = !children.length ? null
    : children.length === node.children?.length && children.every((child, index) => child === node.children?.[index])
      ? node : { ...node, children }
  // At the exact limit, trailing zero-width nodes can differ from a fully
  // revealed subtree. Only a positive remainder establishes the reusable form.
  if (budget.remaining > 0) cache.set(node, { consumed: before - budget.remaining, clipped })
  return clipped
}

const clipPreviewBlock = (
  block: PreviewBlock,
  evidenceByReference: ReadonlyMap<string, MaterializedToolEvidence>,
  budget: RevealBudget,
  cache: PreviewClipCache
): PreviewBlock | null => {
  const node = clipPreviewInline(block.node, evidenceByReference, budget, cache)
  return node ? { ...block, node } : null
}

const clipCanonicalInline = (
  inline: InlineNode,
  evidenceById: ReadonlyMap<string, EvidenceItem>,
  citationSizeById: ReadonlyMap<string, number>,
  budget: RevealBudget
): InlineNode | null => {
  if (inline.type === 'text' || inline.type === 'link') {
    const text = takeVisible(inline.text, budget)
    // Preserve completed inline identity while only the reveal frontier changes.
    return text ? (text === inline.text ? inline : { ...inline, text }) : null
  }
  if (inline.type === 'inline_math') {
    const value = takeVisible(inline.value, budget)
    return value ? { type: 'text', node_id: inline.node_id, marks: [], text: value } : null
  }
  if (inline.type === 'soft_break') {
    if (budget.remaining <= 0) return null
    budget.remaining -= 1
    return inline
  }
  if (inline.type === 'hard_break') return budget.remaining > 0 ? inline : null
  if (inline.type === 'evidence_value') {
    const visible = inline.display_value ?? evidenceDisplayValue(evidenceById.get(inline.evidence_id))
    if (visible.length <= budget.remaining) {
      budget.remaining -= visible.length
      return inline
    }
    const text = takeVisible(visible, budget)
    return text ? { type: 'text', node_id: inline.node_id, marks: inline.marks, text } : null
  }
  const visible = String(citationSizeById.get(inline.citation_group_id) ?? 0)
  if (visible.length <= budget.remaining) {
    budget.remaining -= visible.length
    return inline
  }
  const text = takeVisible(visible, budget)
  return text ? { type: 'text', node_id: inline.node_id, marks: [], text } : null
}

const clipCanonicalInlines = (
  inlines: InlineNode[],
  evidenceById: ReadonlyMap<string, EvidenceItem>,
  citationSizeById: ReadonlyMap<string, number>,
  budget: RevealBudget
): InlineNode[] =>
  inlines.flatMap((inline) => {
    const clipped = clipCanonicalInline(inline, evidenceById, citationSizeById, budget)
    return clipped ? [clipped] : []
  })

const clipCanonicalBlock = (
  block: AnswerBlock,
  evidenceById: ReadonlyMap<string, EvidenceItem>,
  citationSizeById: ReadonlyMap<string, number>,
  budget: RevealBudget
): AnswerBlock | null => {
  if (block.type === 'paragraph' || block.type === 'heading' || block.type === 'notice') {
    const inlines = clipCanonicalInlines(block.inlines, evidenceById, citationSizeById, budget)
    return inlines.length > 0 ? { ...block, inlines } : null
  }
  if (block.type === 'code_block' || block.type === 'math_block') {
    const value = takeVisible(block.value, budget)
    return value ? { ...block, value } : null
  }
  if (
    block.type === 'thematic_break' ||
    block.type === 'artifact_ref' ||
    block.type === 'proposal_ref'
  ) {
    return null
  }
  if (block.type === 'blockquote') {
    const blocks = clipCanonicalBlocksWithBudget(
      block.blocks,
      evidenceById,
      citationSizeById,
      budget
    )
    return blocks.length > 0 ? { ...block, blocks } : null
  }
  if (block.type === 'list') {
    const items = block.items.flatMap((item) => {
      const blocks = clipCanonicalBlocksWithBudget(
        item.blocks,
        evidenceById,
        citationSizeById,
        budget
      )
      return blocks.length > 0 ? [{ ...item, blocks }] : []
    })
    return items.length > 0 ? { ...block, items } : null
  }
  const header = block.header.map((cell) => ({
    ...cell,
    inlines: clipCanonicalInlines(cell.inlines, evidenceById, citationSizeById, budget),
  }))
  const rows = block.rows.map((row) =>
    row.map((cell) => ({
      ...cell,
      inlines: clipCanonicalInlines(cell.inlines, evidenceById, citationSizeById, budget),
    }))
  )
  return header.some((cell) => cell.inlines.length > 0) ||
    rows.some((row) => row.some((cell) => cell.inlines.length > 0))
    ? { ...block, header, rows }
    : null
}

function clipCanonicalBlocksWithBudget(
  blocks: AnswerBlock[],
  evidenceById: ReadonlyMap<string, EvidenceItem>,
  citationSizeById: ReadonlyMap<string, number>,
  budget: RevealBudget
): AnswerBlock[] {
  return blocks.flatMap((block) => {
    const clipped = clipCanonicalBlock(block, evidenceById, citationSizeById, budget)
    return clipped ? [clipped] : []
  })
}

const STREAM_REVEAL_FRAME_MS = 16
const STREAM_REVEAL_MIN_CHARS = 12
const STREAM_REVEAL_MAX_CHARS = 48
const STREAM_REVEAL_TARGET_FRAMES = 45

// Publish the first frame of a verified document with the work receipt. Later
// frames continue from the same cursor, including any visible preview prefix.
const liveRevealCursor = (source: RevealDescriptor, revealed: number) =>
  Math.min(source.target.length, revealed || (source.kind === 'canonical' ? STREAM_REVEAL_MIN_CHARS : 0))

const initialRevealState = (source: RevealDescriptor): RevealState => {
  const animate = source.revealOrigin === 'live'
  return {
    itemId: source.itemId,
    target: source.target,
    revealedChars: animate ? liveRevealCursor(source, 0) : source.target.length,
    animate,
  }
}

const reconcileRevealState = (current: RevealState, source: RevealDescriptor): RevealState => {
  if (current.itemId !== source.itemId) {
    // The row mounts the reveal cursor before the canonical item id exists.
    // A pending → real identity change must keep that cursor, or a batched
    // terminal frame paints the whole answer on first commit.
    if (current.animate) {
      return {
        itemId: source.itemId,
        target: source.target,
        revealedChars: liveRevealCursor(source, current.revealedChars),
        animate: true,
      }
    }
    return initialRevealState(source)
  }
  // Once a live cursor is moving, settlement may flip origin to immediate
  // without snapping this instance to a full paint.
  const animate = current.animate || source.revealOrigin === 'live'
  return {
    itemId: current.itemId,
    target: source.target,
    // The cursor lives in rendered-text coordinates. A Markdown preview may
    // become a typed canonical tree without its syntax characters, but the
    // amount already shown must never jump back to a raw-string common prefix.
    revealedChars: animate
      ? liveRevealCursor(source, current.revealedChars)
      : source.target.length,
    animate,
  }
}

const useAnswerReveal = (source: RevealDescriptor) => {
  const shouldReduceMotion = useReducedMotion()
  const visibility = usePageVisibility()
  const visibilityGeneration = useRef(visibility.generation)
  const [state, setState] = useState<RevealState>(() => initialRevealState(source))
  const fallback = reconcileRevealState(state, source)
  // Background content has already arrived. Resume at that snapshot rather than
  // replaying seconds of missed visual frames; new foreground deltas still animate.
  const resumed = visibilityGeneration.current !== visibility.generation
  if (resumed || !visibility.visible) fallback.revealedChars = fallback.target.length
  const isRevealing = fallback.animate && fallback.revealedChars !== fallback.target.length

  useEffect(() => {
    setState((current) => {
      const next = reconcileRevealState(current, source)
      if (resumed || !visibility.visible) next.revealedChars = next.target.length
      if (
        current.itemId === next.itemId &&
        current.target === next.target &&
        current.revealedChars === next.revealedChars &&
        current.animate === next.animate
      ) {
        return current
      }
      return next
    })
    visibilityGeneration.current = visibility.generation
  }, [source, resumed, visibility])

  useEffect(() => {
    if (!isRevealing || !visibility.visible) return undefined
    if (shouldReduceMotion) {
      setState((current) => ({ ...current, revealedChars: current.target.length }))
      return undefined
    }

    // Stream updates extend the target, not the frame deadline. Resetting a
    // timeout on each new source starves first paint during buffered bursts.
    const timer = window.setInterval(() => {
      setState((current) => {
        const remaining = current.target.length - current.revealedChars
        if (!current.animate || remaining <= 0) return current
        const step = Math.min(
          STREAM_REVEAL_MAX_CHARS,
          Math.max(STREAM_REVEAL_MIN_CHARS, Math.ceil(remaining / STREAM_REVEAL_TARGET_FRAMES))
        )
        return {
          ...current,
          revealedChars: Math.min(current.target.length, current.revealedChars + step),
        }
      })
    }, STREAM_REVEAL_FRAME_MS)
    return () => window.clearInterval(timer)
  }, [isRevealing, shouldReduceMotion, visibility.visible])

  return {
    revealedChars: fallback.revealedChars,
    isRevealing,
  }
}

const renderInline = (inline: InlineNode, context: RenderContext, path: string): ReactNode => {
  if (inline.type === 'text') {
    return (
      <Marked key={path} marks={inline.marks}>
        {inline.text}
      </Marked>
    )
  }
  if (inline.type === 'link') {
    // Historical documents can contain unresolved authoring URLs. Keep their
    // visible label, without navigation or inferred evidence, rather than
    // allowing one unsafe link to crash the entire conversation.
    if (!isSafeHref(inline.href)) {
      return (
        <Marked key={path} marks={inline.marks}>
          {inline.text}
        </Marked>
      )
    }
    return (
      <Marked key={path} marks={inline.marks}>
        <ChatSourceLink
          href={inline.href}
          title={inline.title ?? undefined}
          target={inline.href.startsWith('http') ? '_blank' : undefined}
          rel={inline.href.startsWith('http') ? 'noreferrer' : undefined}
          className={answerPresentation.link}
        >
          {inline.text}
        </ChatSourceLink>
      </Marked>
    )
  }
  if (inline.type === 'inline_math')
    return <MathMarkup key={path} value={inline.value} displayMode={false} />
  if (inline.type === 'soft_break') return <Fragment key={path}> </Fragment>
  if (inline.type === 'hard_break') return <br key={path} />

  if (inline.type === 'evidence_value') {
    const evidence = context.evidenceById.get(inline.evidence_id)
    if (!evidence) throw new ProtocolViolation(`Unknown evidence "${inline.evidence_id}"`)
    const sources = context.attribution.edges
      .find((edge) => edge.edge_id === inline.edge_id)!
      .bindings.filter((binding) => binding.value_mention_ids.includes(inline.mention_id))
      .map((binding) => context.evidenceById.get(binding.evidence_id)!)
    const assessment = context.assessmentByClaimId.get(inline.claim_id)
    const isVerifying =
      context.postHocVerificationPending && context.verifyingEvidenceIds.has(evidence.evidence_id)
    const wasPostHocChecked = context.postHocCheckedEvidenceIds.has(evidence.evidence_id)
    const wasPostHocVerified = context.postHocVerifiedEvidenceIds.has(evidence.evidence_id)
    const displayLabel = evidenceDisplayLabel(evidence)
    return (
      <Marked key={path} marks={inline.marks}>
        <EvidencePopover
          evidence={sources}
          context={context}
          claimIds={[inline.claim_id]}
          sentence={
            context.displaySpans.get(
              context.attribution.claims.find((claim) => claim.claim_id === inline.claim_id)
                ?.answer_span_id ?? ''
            ) ?? displayLabel
          }
          label={`Inspect evidence for ${displayLabel}`}
          title={`Evidence for ${displayLabel}`}
          triggerClassName={cn(
            'inline rounded-sm tabular-nums underline decoration-1 decoration-dotted underline-offset-2 transition-colors',
            evidenceValueTextClass(assessment, wasPostHocVerified),
            evidenceValueDecorationClass(assessment)
          )}
        >
          <span
            data-evidence-id={evidence.evidence_id}
            data-claim-status={assessment?.status ?? 'unassessed'}
            data-posthoc-checked={wasPostHocChecked ? 'true' : undefined}
            data-posthoc-verifying={isVerifying ? 'true' : undefined}
            className="cursor-pointer"
          >
            <VerifyingNumber
              active={isVerifying}
              decorationClass={evidenceValueDecorationClass(assessment)}
              value={inline.display_value ?? evidenceDisplayValue(evidence)}
            />
          </span>
        </EvidencePopover>
      </Marked>
    )
  }

  const group = context.attribution.citation_groups.find(
    (candidate) => candidate.citation_group_id === inline.citation_group_id
  )
  if (!group) throw new ProtocolViolation(`Unknown citation group "${inline.citation_group_id}"`)
  const sentenceSpan = context.attribution.sentence_spans.find(
    (candidate) => candidate.span_id === group.sentence_span_id
  )
  if (!sentenceSpan)
    throw new ProtocolViolation(`Unknown sentence span "${group.sentence_span_id}"`)
  const evidenceIds = canonicalCitationEvidenceIds(context.attribution, group)
  const evidence = evidenceIds.map((evidenceId) => {
    const item = context.evidenceById.get(evidenceId)
    if (!item) throw new ProtocolViolation(`Unknown evidence "${evidenceId}"`)
    return item
  })
  if (usesSourcePill(evidence)) {
    return <SourceCitation key={path} evidence={evidence} context={context} edgeIds={group.edge_ids}
      sentence={context.displaySpans.get(sentenceSpan.span_id) ?? sentenceSpan.quote} />
  }
  return (
    <EvidencePopover
      key={path}
      evidence={evidence}
      context={context}
      claimIds={context.attribution.edges
        .filter((edge) => group.edge_ids.includes(edge.edge_id))
        .map((edge) => edge.claim_id)}
      sentence={context.displaySpans.get(sentenceSpan.span_id) ?? sentenceSpan.quote}
      label={`Inspect ${evidence.length} ${evidence.length === 1 ? 'evidence item' : 'evidence items'}`}
      title="Evidence for this sentence"
      allowInitialOpen={false}
    >
      <sup className="ml-0 mr-[3px] inline-flex h-4 shrink-0 cursor-pointer items-center justify-center p-0 text-[10px] font-bold leading-none tabular-nums text-link">
        {evidence.length === 1 ? '1' : evidence.length}
      </sup>
    </EvidencePopover>
  )
}

const InlineSequence = ({
  inlines,
  context,
  path,
}: { inlines: InlineNode[]; context: RenderContext; path: string }) => {
  const elements = useMemo(
    () => new WeakMap<InlineNode, { path: string; node: ReactNode }>(),
    [context]
  )
  return (
    <>
      {inlines.map((inline, index) => {
        if (inline.type === 'link' && pluginForSource(inline.href)) {
          const next = inlines.slice(index + 1).find((candidate) =>
            !(candidate.type === 'text' && !candidate.text.trim()) && candidate.type !== 'soft_break'
          )
          if (next?.type === 'terminal_citation') {
            const group = context.attribution.citation_groups.find((candidate) =>
              candidate.citation_group_id === next.citation_group_id)
            const ids = group ? canonicalCitationEvidenceIds(context.attribution, group) : []
            // Only fold a link into its own canonical citation, never an
            // unrelated link or evidence inferred from the URL alone.
            if (ids.length > 0 && ids.every((id) => {
              const evidence = context.evidenceById.get(id)
              return evidence && metadataString(evidence, 'plugin') === 'gmail' &&
                (metadataString(evidence, 'url') ?? sourceForEvidence(evidence, context)?.uri) === inline.href
            })) return null
          }
        }
        const inlinePath = `${path}.inline.${index}`
        const cached = elements.get(inline)
        if (cached?.path === inlinePath) return cached.node
        const node = renderInline(inline, context, inlinePath)
        elements.set(inline, { path: inlinePath, node })
        return node
      })}
    </>
  )
}

const JsonArtifact = ({ data }: { data: unknown }) => (
  <pre className="my-5 max-h-[32rem] overflow-auto rounded-xl border border-border bg-inverse p-4 font-mono text-[11px] leading-5 text-inverse-foreground">
    {JSON.stringify(data, null, 2)}
  </pre>
)

const ArtifactCaption = ({ artifact }: { artifact: ArtifactPayload }) => (
  <figcaption className="border-b border-border px-4 py-3 text-[12px] font-medium text-strong">
    {artifact.name}
  </figcaption>
)

type ArtifactTableColumn = { key: string; label: string; index: number }
type ArtifactTableRow = unknown[] | Record<string, unknown>

const artifactTable = (
  data: unknown
): { columns: ArtifactTableColumn[]; rows: ArtifactTableRow[] } | null => {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null
  const table = data as Record<string, unknown>
  if (!Array.isArray(table.rows)) return null
  const rows = table.rows.filter(
    (row): row is ArtifactTableRow => Array.isArray(row) || (!!row && typeof row === 'object')
  )
  const declaredColumns = Array.isArray(table.columns) ? table.columns : []
  let columns = declaredColumns.flatMap((column, index): ArtifactTableColumn[] => {
    if (typeof column === 'string' || typeof column === 'number') {
      return [{ key: String(column), label: String(column), index }]
    }
    if (!column || typeof column !== 'object' || Array.isArray(column)) return []
    const descriptor = column as Record<string, unknown>
    const key = descriptor.key
    if (typeof key !== 'string' && typeof key !== 'number') return []
    return [{ key: String(key), label: String(descriptor.label ?? key), index }]
  })
  const firstRow = rows[0]
  if (columns.length === 0 && Array.isArray(firstRow)) {
    columns = firstRow.map((_, index) => ({
      key: String(index),
      label: `Column ${index + 1}`,
      index,
    }))
  } else if (columns.length === 0 && firstRow && !Array.isArray(firstRow)) {
    columns = Object.keys(firstRow).map((key, index) => ({ key, label: key, index }))
  }
  return columns.length > 0 ? { columns, rows } : null
}

const artifactTableCell = (row: ArtifactTableRow, column: ArtifactTableColumn): string => {
  const value = Array.isArray(row) ? row[column.index] : row[column.key]
  if (value === null || value === undefined) return '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

const InlineArtifact = ({ artifact }: { artifact: ArtifactPayload }) => {
  if (artifact.content.kind !== 'inline') {
    throw new ProtocolViolation(`Artifact "${artifact.artifact_id}" is not inline`)
  }
  if (artifact.mime === GENUI_MIME) return <GenUiArtifact artifact={artifact} />
  const data = artifact.content.data
  const table = artifact.kind === 'table' ? artifactTable(data) : null
  if (table) {
    return (
      <figure className="my-6 overflow-hidden rounded-xl border border-border bg-background">
        <ArtifactCaption artifact={artifact} />
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] border-collapse text-left">
            <thead className="bg-surface-soft">
              <tr>
                {table.columns.map((column) => (
                  <th
                    key={String(column.key)}
                    className="border-b border-border px-4 py-2.5 text-[11px] font-medium text-muted-foreground"
                  >
                    {String(column.label ?? column.key)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((row, index) => (
                <tr
                  key={`${JSON.stringify(row)}:${index}`}
                  className="border-b border-border-soft last:border-0"
                >
                  {table.columns.map((column) => (
                    <td key={column.key} className="px-4 py-3 text-[12px] text-strong">
                      {artifactTableCell(row, column)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </figure>
    )
  }
  if (
    (artifact.kind === 'image' || artifact.kind === 'chart') &&
    artifact.mime.startsWith('image/') &&
    typeof data === 'string'
  ) {
    return (
      <figure className="my-6 overflow-hidden rounded-xl border border-border bg-background">
        <ArtifactCaption artifact={artifact} />
        <img
          src={data}
          alt={artifact.name}
          className="h-auto max-h-[40rem] w-full object-contain"
        />
      </figure>
    )
  }
  if (typeof data === 'string') {
    return (
      <figure className="my-5 rounded-xl border border-border bg-surface-soft px-4 py-3">
        <figcaption className="mb-2 text-[11px] font-medium text-muted-foreground">
          {artifact.name}
        </figcaption>
        <pre className="whitespace-pre-wrap font-[inherit] text-[13px] leading-6 text-strong">
          {data}
        </pre>
      </figure>
    )
  }
  return <JsonArtifact data={data} />
}

type StoredArtifactResource =
  | { status: 'loading' }
  | { status: 'ready'; url: string | null; text: string | null }
  | { status: 'integrity-error' }
  | { status: 'error' }

const storedArtifactNeedsText = (kind: ArtifactPayload['kind'], mime: string): boolean =>
  mime === 'application/json' ||
  mime.startsWith('text/') ||
  ['json', 'markdown', 'text', 'formula', 'timeseries'].includes(kind)

const StoredArtifact = ({ artifact, href }: { artifact: ArtifactPayload; href: string }) => {
  const [resource, setResource] = useState<StoredArtifactResource>({ status: 'loading' })
  const { kind, mime } = artifact

  useEffect(() => {
    const controller = new AbortController()
    let objectUrl: string | null = null
    setResource({ status: 'loading' })

    void customFetchBlob(
      href,
      { sha256: artifact.sha256, byteLength: artifact.byte_length },
      { method: 'GET', headers: { Accept: artifact.mime } },
      controller.signal
    )
      .then(async (blob) => {
        const text = storedArtifactNeedsText(kind, mime) ? await blob.text() : null
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setResource({ status: 'ready', url: objectUrl, text })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setResource({
            status: error instanceof ArtifactIntegrityError ? 'integrity-error' : 'error',
          })
        }
      })

    return () => {
      controller.abort()
      if (objectUrl !== null) URL.revokeObjectURL(objectUrl)
    }
  }, [href, kind, mime, artifact.sha256, artifact.byte_length])

  if (resource.status === 'loading') {
    return (
      <figure className="my-5 rounded-xl border border-border bg-surface-soft px-4 py-3">
        <figcaption className="text-[11px] font-medium text-muted-foreground">{artifact.name}</figcaption>
        <p className="mt-2 text-[13px] text-muted-foreground">Loading artifact…</p>
      </figure>
    )
  }
  if (resource.status === 'error') {
    return (
      <figure className="my-5 rounded-xl border border-border bg-surface-soft px-4 py-3">
        <figcaption className="text-[11px] font-medium text-muted-foreground">{artifact.name}</figcaption>
        <p className="mt-2 text-[13px] text-secondary-text">Artifact unavailable.</p>
      </figure>
    )
  }
  if (resource.status === 'integrity-error') {
    return (
      <figure className="my-5 rounded-xl border border-red-edge bg-red-soft px-4 py-3">
        <figcaption className="text-[11px] font-medium text-red-ink">{artifact.name}</figcaption>
        <p className="mt-2 text-[13px] text-red-ink">Artifact integrity check failed.</p>
      </figure>
    )
  }
  if (
    (artifact.kind === 'image' || artifact.kind === 'chart') &&
    artifact.mime.startsWith('image/')
  ) {
    return (
      <figure className="my-6 overflow-hidden rounded-xl border border-border bg-background">
        <ArtifactCaption artifact={artifact} />
        <img
          src={resource.url ?? undefined}
          alt={artifact.name}
          className="h-auto max-h-[40rem] w-full object-contain"
        />
      </figure>
    )
  }
  if (resource.text !== null) {
    return (
      <figure className="my-5 rounded-xl border border-border bg-surface-soft px-4 py-3">
        <figcaption className="mb-2 text-[11px] font-medium text-muted-foreground">
          {artifact.name}
        </figcaption>
        <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap font-mono text-[11px] leading-5 text-strong">
          {resource.text}
        </pre>
        <a
          href={resource.url ?? undefined}
          download={artifact.name}
          className="mt-3 inline-flex text-[13px] font-medium text-strong underline decoration-disabled underline-offset-2 transition-colors hover:decoration-strong focus-visible:decoration-foreground"
        >
          Download file
        </a>
      </figure>
    )
  }
  return (
    <figure className="my-5 rounded-xl border border-border bg-surface-soft px-4 py-3">
      <figcaption className="text-[11px] font-medium text-muted-foreground">{artifact.name}</figcaption>
      <a
        href={resource.url ?? undefined}
        download={artifact.name}
        className="mt-2 inline-flex text-[13px] font-medium text-strong underline decoration-disabled underline-offset-2 transition-colors hover:decoration-strong focus-visible:decoration-foreground"
      >
        Download file
      </a>
    </figure>
  )
}

const Artifact = ({ artifact }: { artifact: ArtifactPayload }) => {
  if (artifact.content.kind === 'stored') {
    return <StoredArtifact artifact={artifact} href={artifact.content.href} />
  }
  return <InlineArtifact artifact={artifact} />
}

type RenderBlockEnvironment = {
  context: RenderContext | null
}

const canonicalContext = (environment: RenderBlockEnvironment): RenderContext => {
  if (!environment.context) throw new ProtocolViolation('Canonical answer context is unavailable')
  return environment.context
}

const renderBlock = (
  block: AnswerBlock,
  environment: RenderBlockEnvironment,
  path: string
): ReactNode => {
  if (block.type === 'paragraph') {
    const contents =
      <InlineSequence
          inlines={block.inlines}
          context={canonicalContext(environment)}
          path={path}
        />
    return (
      <p key={path} data-answer-structural-path={path} className={answerPresentation.paragraph}>
        {contents}
      </p>
    )
  }
  if (block.type === 'heading') {
    const headingLevel = block.level
    const contents =
      <InlineSequence
          inlines={block.inlines}
          context={canonicalContext(environment)}
          path={path}
        />
    if (headingLevel === 1)
      return (
        <h1 key={path} data-answer-structural-path={path} className={answerPresentation.heading1}>
          {contents}
        </h1>
      )
    if (headingLevel === 2)
      return (
        <h2 key={path} data-answer-structural-path={path} className={answerPresentation.heading2}>
          {contents}
        </h2>
      )
    if (headingLevel === 3)
      return (
        <h3 key={path} data-answer-structural-path={path} className={answerPresentation.heading3}>
          {contents}
        </h3>
      )
    const Heading = `h${Math.min(6, Math.max(4, headingLevel))}` as 'h4' | 'h5' | 'h6'
    return (
      <Heading key={path} data-answer-structural-path={path} className={answerPresentation.heading4}>
        {contents}
      </Heading>
    )
  }
  if (block.type === 'code_block')
    return (
      <pre key={path} data-answer-structural-path={path} className={answerPresentation.codeBlock}>
        <code data-language={block.language ?? undefined}>{block.value}</code>
      </pre>
    )
  if (block.type === 'math_block')
    return <MathMarkup key={path} value={block.value} displayMode />
  if (block.type === 'thematic_break')
    return (
      <hr
        key={path}
        data-answer-structural-path={path}
        className={answerPresentation.thematicBreak}
      />
    )
  if (block.type === 'notice')
    return (
      <aside
        key={path}
        data-answer-structural-path={path}
        className={cn(
          'my-5 rounded-r-lg border-l-2 px-4 py-3 text-[13px] leading-6',
          block.tone === 'error'
            ? 'border-red-500 bg-red-soft text-red-ink'
            : block.tone === 'warning'
              ? 'border-amber-500 bg-amber-soft text-amber-ink'
              : 'border-subtle bg-surface-soft text-strong'
        )}
      >
        <InlineSequence
          inlines={block.inlines}
          context={canonicalContext(environment)}
          path={path}
        />
      </aside>
    )
  if (block.type === 'blockquote')
    return (
      <blockquote
        key={path}
        data-answer-structural-path={path}
        className={answerPresentation.blockquote}
      >
        {block.blocks.map((child, index) =>
          renderBlock(
            child,
            environment,
            `${path}.block.${index}`
          )
        )}
      </blockquote>
    )
  if (block.type === 'list') {
    const Tag = block.ordered ? 'ol' : 'ul'
    return (
      <Tag
        key={path}
        data-answer-structural-path={path}
        start={block.ordered ? (block.start ?? undefined) : undefined}
        className={cn(answerPresentation.list, block.ordered ? 'list-decimal' : 'list-disc')}
      >
        {block.items.map((item, itemIndex) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: The structural ordinal is the stable preview-to-canonical identity.
          <li key={`${path}.item.${itemIndex}`} className={cn(answerPresentation.listItem, item.checked != null && 'list-none')}>
            {item.checked != null && <input type="checkbox" checked={item.checked} disabled className="mr-2" />}
            {item.blocks.map((child, blockIndex) =>
              renderBlock(
                child,
                environment,
                `${path}.item.${itemIndex}.block.${blockIndex}`
              )
            )}
          </li>
        ))}
      </Tag>
    )
  }
  if (block.type === 'table')
    return (
      <div
        key={path}
        data-answer-structural-path={path}
        data-vql-result={block.result_evidence_id ?? undefined}
        className={answerPresentation.tableViewport}
      >
        <VestryDataTable stickyChatHeader className={answerPresentation.table}>
          <thead>
            <tr>
              {block.header.map((cell, cellIndex) => (
                <th
                  key={`${path}.header.${cellIndex}`}
                  className={answerPresentation.tableHeadCell}
                  style={{ textAlign: block.header[cellIndex].alignment ?? undefined }}
                >
                  {<InlineSequence
                      inlines={(cell as { inlines: InlineNode[] }).inlines}
                      context={canonicalContext(environment)}
                      path={`${path}.header.${cellIndex}`}
                    />}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.rows.map((row, rowIndex) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: The structural ordinal is the stable preview-to-canonical identity.
              <tr key={`${path}.row.${rowIndex}`}>
                {row.map((cell, cellIndex) => (
                  <td
                    key={`${path}.row.${rowIndex}.cell.${cellIndex}`}
                    className={answerPresentation.tableBodyCell}
                    style={{ textAlign: block.rows[rowIndex][cellIndex].alignment ?? undefined }}
                  >
                    {<InlineSequence
                        inlines={(cell as { inlines: InlineNode[] }).inlines}
                        context={canonicalContext(environment)}
                        path={`${path}.row.${rowIndex}.cell.${cellIndex}`}
                      />}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </VestryDataTable>
      </div>
    )
  if (block.type === 'artifact_ref') {
    const context = canonicalContext(environment)
    const artifact = context.artifactsById.get(block.artifact_id)
    if (!artifact) throw new ProtocolViolation(`Unknown artifact "${block.artifact_id}"`)
    if (artifact.mime === GENUI_MIME) {
      return (
        <GenUiArtifact
          key={artifact.artifact_id}
          artifact={artifact}
          renderEvidence={(id, value) => {
            const evidence = context.evidenceById.get(id)
            if (!evidence) throw new ProtocolViolation(`Unknown chart evidence "${id}"`)
            return (
              <EvidencePopover
                evidence={[evidence]}
                context={context}
                sentence={evidence.label}
                label={`View source: ${evidence.label}`}
                title={evidence.label}
              >
                {value}
              </EvidencePopover>
            )
          }}
        />
      )
    }
    return (
      <section key={path} data-answer-artifact={block.artifact_id}>
        {context.renderArtifactRef?.(artifact) ?? <Artifact artifact={artifact} />}
      </section>
    )
  }
  const context = canonicalContext(environment)
  const proposal = context.renderProposalRef?.(block.group_id)
  // Explicit omission: compact previews and cards already shown in a batch.
  if (proposal === false) return null
  if (proposal === undefined || proposal === null)
    throw new ProtocolViolation(`Unknown proposal group "${block.group_id}"`)
  return (
    <section key={path} className="mb-4" data-answer-proposal={block.group_id}>
      {proposal}
    </section>
  )
}

const NO_ARTIFACTS: ArtifactPayload[] = []
const NO_LIVE_EVIDENCE: MaterializedToolEvidence[] = []

/**
 * Memoized: a completed answer never changes, but its parent row re-renders on
 * every stream tick of a *later* turn, and re-walking the block tree for each
 * past answer is what makes a long session feel slow.
 */
export const AttributedAnswerRenderer = memo(function AttributedAnswerRenderer({
  source,
  artifacts = NO_ARTIFACTS,
  renderArtifactRef,
  renderProposalRef,
  onEvidenceSelect,
  postHocVerification,
  postHocVerificationPending = false,
  streamComplete = false,
  onRevealComplete,
  initialOpenEvidenceId,
  className,
}: AttributedAnswerRendererProps) {
  const document = source.kind === 'canonical' ? source.document : null
  const attribution = source.kind === 'canonical' ? source.attribution : null
  // Terminal/reveal-origin changes retain the validated graph and its indexes.
  const parsed = useMemo<AttributedAnswer | null>(
    () => document && attribution ? { document, attribution } : null,
    [document, attribution]
  )
  const resolved = { source, parsed }
  const previewMarkdown = source.kind === 'preview' ? source.markdown : null
  const { blocks: previewBlocks, documentScoped } = usePreviewMarkdown(previewMarkdown)
  const liveEvidence = resolved.source.kind === 'preview' && resolved.source.liveEvidence.length ? resolved.source.liveEvidence : NO_LIVE_EVIDENCE
  const previewEvidence = useMemo(() => previewEvidenceIndex(liveEvidence), [liveEvidence])
  const visibleTarget = useMemo(
    () =>
      resolved.source.kind === 'preview'
        ? previewVisibleText(previewBlocks, previewEvidence)
        : resolved.parsed ? canonicalVisibleText(resolved.parsed.document, resolved.parsed.attribution) : '',
    [previewBlocks, previewEvidence, resolved.parsed]
  )
  const reveal = useAnswerReveal({
    kind: resolved.source.kind,
    itemId: resolved.source.itemId,
    revealOrigin: resolved.source.revealOrigin,
    target: visibleTarget,
  })
  const revealedDocumentDigest =
    streamComplete && !reveal.isRevealing ? document?.digest : undefined
  useEffect(() => {
    if (revealedDocumentDigest) onRevealComplete?.(revealedDocumentDigest)
  }, [revealedDocumentDigest, onRevealComplete])
  const verifyingEvidenceIds = useMemo(
    () =>
      resolved.parsed
        ? postHocVerifiableNumericEvidenceIds(resolved.parsed.attribution)
        : new Set<string>(),
    [resolved.parsed]
  )
  const context = useMemo<RenderContext | null>(() => {
    if (!resolved.parsed) return null
    return {
      attribution: resolved.parsed.attribution,
      displaySpans: attributedAnswerDisplaySpans(resolved.parsed),
      evidenceById: new Map(
        resolved.parsed.attribution.evidence.map((item) => [item.evidence_id, item])
      ),
      assessmentByClaimId: new Map(
        resolved.parsed.attribution.assessments
          .filter((assessment) => assessment.authoritative)
          .map((assessment) => [assessment.claim_id, assessment])
      ),
      verifiedConfidenceByEvidenceId: new Map(
        (postHocVerification?.evidence ?? []).flatMap((item) =>
          item.verifiedConfidence == null
            ? []
            : ([[item.evidenceId, item.verifiedConfidence]] as const)
        )
      ),
      postHocCheckedEvidenceIds: new Set(
        (postHocVerification?.evidence ?? []).map((item) => item.evidenceId)
      ),
      postHocVerifiedEvidenceIds: new Set(
        (postHocVerification?.evidence ?? [])
          .filter((item) => item.status === 'passed' && item.verifiedConfidence === 1)
          .map((item) => item.evidenceId)
      ),
      verifyingEvidenceIds,
      postHocVerificationPending,
      artifactsById: new Map(artifacts.map((artifact) => [artifact.artifact_id, artifact])),
      renderArtifactRef,
      renderProposalRef,
      onEvidenceSelect,
      initialOpenEvidenceId,
    }
  }, [
    artifacts,
    onEvidenceSelect,
    resolved.parsed,
    postHocVerification,
    postHocVerificationPending,
    initialOpenEvidenceId,
    renderArtifactRef,
    renderProposalRef,
    verifyingEvidenceIds,
  ])

  // Cached elements and clips contain resolved evidence values.
  const previewCaches = useMemo(() => ({
    clips: new WeakMap() as PreviewClipCache,
    elements: new WeakMap() as PreviewElementCache,
  }), [previewEvidence])
  const previewProjection = useMemo(
    () => createRevealProjection(previewBlocks, (block, budget) =>
      clipPreviewBlock(block, previewEvidence, budget, previewCaches.clips)),
    [previewBlocks, previewEvidence, previewCaches]
  )
  const canonicalProjection = useMemo(() => {
    if (!resolved.parsed) return null
    const { document, attribution } = resolved.parsed
    const evidenceById = new Map(attribution.evidence.map((item) => [item.evidence_id, item] as const))
    const citationSizeById = canonicalCitationSizes(attribution)
    return createRevealProjection(document.blocks, (block, budget) =>
      clipCanonicalBlock(block, evidenceById, citationSizeById, budget))
  }, [resolved.parsed])
  const environment = useMemo<RenderBlockEnvironment>(() => ({
    context,
  }), [context])

  const canonicalBlockElements = useMemo(() =>
    new WeakMap<AnswerBlock, { path: string; node: ReactNode }>(), [context])
  const liveCharts = useMemo(() => latestGenUiArtifacts(artifacts), [artifacts])
  const { isRevealing, revealedChars } = reveal
  const previewContent = useMemo(() => {
    if (previewMarkdown === null) return null
    const blocks = isRevealing ? previewProjection(revealedChars) : previewBlocks
    // Link definitions and footnote numbering depend on the complete document.
    return renderPreviewInlines([], previewEvidence, resolved.source.itemId, blocks,
      documentScoped ? undefined : previewCaches.elements)
  }, [previewMarkdown, isRevealing, revealedChars, previewProjection, previewBlocks,
    previewEvidence, resolved.source.itemId, documentScoped, previewCaches])
  const renderCanonical = resolved.parsed !== null
  if (renderCanonical && resolved.parsed?.document.visibility === 'transient') return null
  if (
    !renderCanonical &&
    liveCharts.length === 0 &&
    visibleTarget.length === 0 &&
    isPendingAnswerItemId(resolved.source.itemId)
  ) {
    return null
  }

  const visibleCanonicalBlocks =
    renderCanonical && resolved.parsed
      ? reveal.isRevealing && canonicalProjection
        ? canonicalProjection(reveal.revealedChars)
        : resolved.parsed.document.blocks
      : []
  const content = renderCanonical
    ? visibleCanonicalBlocks.map((block, index) => {
        const path = `${resolved.source.itemId}.block.${index}`
        const cached = canonicalBlockElements.get(block)
        const node = cached?.path === path ? cached.node : renderBlock(block, environment, path)
        canonicalBlockElements.set(block, { path, node })
        return node
      })
    : previewContent

  return (
    <article
      className={cn('attributed-answer', answerPresentation.article, className)}
      data-answer-item={resolved.source.itemId}
      data-answer-source={resolved.source.kind}
      data-answer-document={renderCanonical ? resolved.parsed?.document.document_id : undefined}
      data-answer-revision={renderCanonical ? resolved.parsed?.document.revision : undefined}
      data-posthoc-verification={postHocVerificationPending ? 'running' : undefined}
      aria-busy={reveal.isRevealing || (resolved.source.kind !== 'canonical' && !streamComplete) || postHocVerificationPending || undefined}
    >
      {content}
      {resolved.source.kind !== 'canonical' &&
        liveCharts.map((artifact) => (
          <GenUiArtifact key={artifact.artifact_id} artifact={artifact} />
        ))}
    </article>
  )
})
