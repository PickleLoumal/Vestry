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
import { motion, useReducedMotion } from 'framer-motion'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { type ReactNode, memo, useEffect, useMemo, useRef, useState } from 'react'

import { VestryAccountPill } from '@/components/accounts/VestryAccountPill'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { CategoryTreeMarker } from '@/components/common/CategoryTreeBranch'
import { MoneyParts } from '@/components/common/MoneyParts'
import {
  DetailPropertyRow,
  MetaStaticPill,
  ReviewDetailSection,
} from '@/components/transactions/review-detail'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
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
  parseAttributedAnswer,
} from '@/shared/api/attribution'
import type { PostHocVerificationResult } from '@/shared/api/posthocVerification'
import type { ArtifactPayload } from '@/shared/api/streaming'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { answerPresentation } from './answerPresentation'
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

export interface AttributedAnswerRendererProps {
  answer: unknown
  artifacts?: ArtifactPayload[]
  renderArtifactRef?: (artifact: ArtifactPayload) => ReactNode
  renderProposalRef?: (groupId: string) => ReactNode
  onEvidenceSelect?: (evidenceId: string) => void
  postHocVerification?: PostHocVerificationResult | null
  postHocVerificationPending?: boolean
  /** Opens the matching production evidence popover on first render, for embedded demos. */
  initialOpenEvidenceId?: string
  className?: string
  renderRoot?: boolean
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
  <VestryAccountPill
    accountName={account.name}
    cardLast4={account.card_last4}
    network={account.card_network}
    variant="account"
    size="sm"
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
  const label =
    description ??
    (currencySuffix
      ? evidenceDisplayLabel(item).replace(currencySuffix, '')
      : evidenceDisplayLabel(item))

  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="min-w-0 truncate text-zinc-900">{label}</span>
      {transactionDate ? (
        <span className="shrink-0 text-[11px] tabular-nums text-zinc-400">{transactionDate}</span>
      ) : null}
      {!transactionDate && periodLabel ? (
        <span className="shrink-0 text-[11px] tabular-nums text-zinc-400">{periodLabel}</span>
      ) : null}
    </span>
  )
}

const EvidenceOptionValue = ({ item }: { item: EvidenceItem }) => {
  const amount = item.quantity ? Number(item.quantity.decimal_value) : Number.NaN
  const currency = item.quantity?.currency
  if (!Number.isFinite(amount) || !currency) return <>{item.display_value}</>

  return <MoneyParts amount={amount} currency={currency} options={currencyMoneyOptions(currency)} />
}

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
        '[&_.katex-error]:text-red-700',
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
    if (mark === 'strong') node = <strong className="font-semibold text-zinc-950">{node}</strong>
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
  if (wasPostHocVerified) return 'text-amber-600'
  if (assessment?.status === 'contradicted') return 'text-red-800'
  if (assessment?.status === 'unsupported' || assessment?.status === 'unverifiable') {
    return 'text-amber-900'
  }
  return 'text-zinc-950'
}

const evidenceValueDecorationClass = (assessment: ClaimAssessment | undefined): string => {
  if (assessment?.status === 'contradicted') {
    return 'decoration-red-400 hover:decoration-red-700'
  }
  if (assessment?.status === 'unsupported' || assessment?.status === 'unverifiable') {
    return 'decoration-amber-400 hover:decoration-amber-700'
  }
  return 'decoration-zinc-400 hover:decoration-zinc-900'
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
    className="inline-flex size-[15px] items-center justify-center text-amber-600"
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
  const amount = item.quantity ? Number(item.quantity.decimal_value) : Number.NaN
  const currency = item.quantity?.currency
  const canRenderMoney = Number.isFinite(amount) && Boolean(currency)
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
          {canRenderMoney && currency ? (
            <MoneyParts
              amount={Math.abs(amount)}
              currency={currency}
              sign={
                transactionType === 'expense' ? '−' : transactionType === 'income' ? '+' : undefined
              }
              options={currencyMoneyOptions(currency)}
            />
          ) : (
            <span className="tabular-nums">{item.display_value}</span>
          )}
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

const EvidenceDetailValue = ({ item }: { item: EvidenceItem }) => {
  const amount = item.quantity ? Number(item.quantity.decimal_value) : Number.NaN
  const currency = item.quantity?.currency
  if (Number.isFinite(amount) && currency) {
    return (
      <MoneyParts amount={amount} currency={currency} options={currencyMoneyOptions(currency)} />
    )
  }
  return <span className="tabular-nums">{item.display_value}</span>
}

const EvidenceMetadataMoney = ({
  amount,
  currency,
}: {
  amount: number
  currency: string
}) => <MoneyParts amount={amount} currency={currency} options={currencyMoneyOptions(currency)} />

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
      <span className="leading-[18px] text-zinc-600">{value}</span>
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
    item.source === 'quant' &&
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
  if (item.source === 'web' || item.source === 'scout' || metadataString(item, 'url') !== null) {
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
          <EvidenceDetailValue item={item} />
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
  const statementBalance = metadataNumber(item, 'statement_balance')
  const minimumPaymentDue = metadataNumber(item, 'minimum_payment_due')
  const paidAmount = metadataNumber(item, 'paid_amount')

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
          <EvidenceMetadataMoney amount={statementBalance} currency={currency} />
        </DetailPropertyRow>
      ) : null}
      {minimumPaymentDue !== null && currency ? (
        <DetailPropertyRow
          label="Minimum payment"
          icon={<HugeiconsIcon icon={CalculatorIcon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceMetadataMoney amount={minimumPaymentDue} currency={currency} />
        </DetailPropertyRow>
      ) : null}
      {paidAmount !== null && currency ? (
        <DetailPropertyRow
          label="Paid"
          icon={<HugeiconsIcon icon={SecurityCheckIcon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceMetadataMoney amount={paidAmount} currency={currency} />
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
          <EvidenceDetailValue item={item} />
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
    feePerPeriod: metadataNumber(item, 'fee_per_period'),
    frequency: metadataString(item, 'frequency'),
    originalAmount: metadataNumber(item, 'original_amount'),
    progress,
    sourceType: metadataString(item, 'source_type'),
    sourceStatus: metadataString(item, 'source_status'),
    sourceUrl: metadataString(item, 'source_url'),
    status,
    tags: metadataStrings(item, 'tags'),
    totalAmount: metadataNumber(item, 'total_amount'),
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
        <EvidenceMetadataMoney amount={snapshot.totalAmount} currency={snapshot.currency} />
      </DetailPropertyRow>
    ) : null}
    {snapshot.originalAmount !== null && snapshot.currency ? (
      <DetailPropertyRow
        label="Principal"
        icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <EvidenceMetadataMoney amount={snapshot.originalAmount} currency={snapshot.currency} />
      </DetailPropertyRow>
    ) : null}
    {snapshot.feePerPeriod !== null && snapshot.currency ? (
      <DetailPropertyRow
        label="Fee per payment"
        icon={<HugeiconsIcon icon={CalculatorIcon} size={14} strokeWidth={1.7} />}
        className="min-h-[30px]"
      >
        <EvidenceMetadataMoney amount={snapshot.feePerPeriod} currency={snapshot.currency} />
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
        <span className="block truncate text-zinc-600" title={snapshot.sourceUrl}>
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
          <EvidenceDetailValue item={item} />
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
          <EvidenceDetailValue item={item} />
        </DetailPropertyRow>
        {formula ? (
          <DetailPropertyRow
            label="Expression"
            icon={<HugeiconsIcon icon={SourceCodeIcon} size={14} strokeWidth={1.7} />}
            className="min-h-[30px]"
          >
            <code className="break-all font-mono text-[11px] text-zinc-700">
              {formula.expression}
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
                <span className="min-w-0 truncate text-zinc-600">{input.label}</span>
                <span className="shrink-0 tabular-nums text-zinc-900">{input.display_value}</span>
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
          <EvidenceDetailValue item={item} />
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
            <span className="text-zinc-600">{filter}</span>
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
  return (
    <div>
      <dl>
        <DetailPropertyRow
          label="Value"
          icon={<HugeiconsIcon icon={Cash01Icon} size={14} strokeWidth={1.7} />}
          className="min-h-[30px]"
        >
          <EvidenceDetailValue item={item} />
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
            <span className="block truncate text-zinc-600" title={url}>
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
        <blockquote className="mb-2 rounded-[10px] bg-zinc-50 px-3 py-2 text-[12px] leading-[18px] text-zinc-700">
          {textSpan.quote}
        </blockquote>
      ) : (
        <p className="mb-2 text-[12px] leading-[18px] text-zinc-700">{item.display_value}</p>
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

const assessedConfidenceForEvidence = (
  item: EvidenceItem,
  context: RenderContext
): number | null => {
  const claimIds = context.attribution.edges.flatMap((edge) =>
    edge.bindings.some((binding) => binding.evidence_id === item.evidence_id) ? [edge.claim_id] : []
  )
  const confidences = claimIds.flatMap((claimId) => {
    const confidence = context.assessmentByClaimId.get(claimId)?.confidence
    return confidence === undefined ? [] : [confidence]
  })
  return confidences.length > 0 ? Math.min(...confidences) : null
}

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
      <span
        aria-hidden={visiblePhase === 'idle' ? true : undefined}
        aria-label={visiblePhase === 'idle' ? undefined : value}
        className={cn(
          'pointer-events-none col-start-1 row-start-1 inline-flex items-baseline whitespace-pre',
          visiblePhase === 'idle' && 'invisible'
        )}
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
                ? 'text-amber-600 [text-shadow:0_0_7px_rgb(245_158_11_/_0.42)]'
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
    </span>
  )
}

const EvidenceInspector = ({
  evidence,
  context,
  sentence,
  title,
}: {
  evidence: EvidenceItem[]
  context: RenderContext
  sentence: string
  title: string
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
          const assessedConfidence = assessedConfidenceForEvidence(item, context)
          const itemConfidence = verifiedConfidence ?? assessedConfidence ?? item.confidence ?? 0
          const itemConfidencePercent = Math.round(itemConfidence * 100)
          const confidenceSource =
            verifiedConfidence !== undefined
              ? 'Verified'
              : wasPostHocChecked
                ? 'Post-hoc checked; generated confidence preserved'
                : 'Generated'
          const confidenceLabel = `${confidenceSource} confidence: ${itemConfidencePercent}%`
          return (
            <VestrySelectionMenuOption
              key={item.evidence_id}
              icon={
                wasPostHocChecked ? (
                  <PostHocConfidenceShield label={confidenceLabel} title={confidenceLabel} />
                ) : (
                  <ConfidenceMeter
                    level={confidenceLevel(itemConfidence)}
                    percent={itemConfidencePercent}
                    showPercent={false}
                    title={confidenceLabel}
                    aria-label={`Confidence: ${itemConfidencePercent}%`}
                  />
                )
              }
              label={<EvidenceOptionLabel item={item} />}
              value={<EvidenceOptionValue item={item} />}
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
      {selectedDetailEvidence ? (
        <VestrySelectionMenuCascade
          side="right"
          style={{ top: 0 }}
          anchorElement={selectedDetail.anchorElement}
          className="w-[300px] px-3 pb-1 pt-1"
          aria-label={`${
            EVIDENCE_DETAIL_TYPE_LABEL[
              evidenceDetailKind(selectedDetailEvidence, context) ?? 'quote'
            ] ?? 'Evidence'
          } details for ${
            metadataString(selectedDetailEvidence, 'transaction_description') ??
            evidenceDisplayLabel(selectedDetailEvidence)
          }`}
        >
          <EvidenceDetails item={selectedDetailEvidence} context={context} />
        </VestrySelectionMenuCascade>
      ) : null}
    </section>
  )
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
}: {
  children: ReactNode
  evidence: EvidenceItem[]
  context: RenderContext
  sentence: string
  label: string
  title: string
  triggerClassName?: string
  allowInitialOpen?: boolean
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
          'rounded-[3px] outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2',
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
      <EvidenceInspector evidence={evidence} context={context} sentence={sentence} title={title} />
    </VestrySelectionMenuContent>
  </Popover>
)

export const LiveEvidenceInline = memo(function LiveEvidenceInline({
  kind,
  references,
}: {
  kind: 'value' | 'cite'
  references: MaterializedToolEvidence[]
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

  if (evidence.length === 0) return null
  const label = evidence.map((item) => evidenceDisplayLabel(item)).join(', ')
  if (kind === 'value') {
    const item = evidence[0]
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
          {item.display_value}
        </span>
      </EvidencePopover>
    )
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
      <sup className="ml-1 mr-0.5 inline-flex size-4 shrink-0 cursor-pointer items-center justify-center rounded-full bg-zinc-100 p-0 text-[10px] font-medium leading-none tabular-nums text-zinc-500 transition-[background-color,color] duration-150 ease-out hover:bg-zinc-900 hover:text-white">
        {evidence.length}
      </sup>
    </EvidencePopover>
  )
})

const renderInline = (inline: InlineNode, context: RenderContext): ReactNode => {
  if (inline.type === 'text') {
    return (
      <Marked key={inline.node_id} marks={inline.marks}>
        {inline.text}
      </Marked>
    )
  }
  if (inline.type === 'link') {
    if (!isSafeHref(inline.href)) throw new ProtocolViolation(`Unsafe answer link "${inline.href}"`)
    return (
      <Marked key={inline.node_id} marks={inline.marks}>
        <a
          href={inline.href}
          title={inline.title ?? undefined}
          target={inline.href.startsWith('http') ? '_blank' : undefined}
          rel={inline.href.startsWith('http') ? 'noreferrer' : undefined}
          className={answerPresentation.link}
        >
          {inline.text}
        </a>
      </Marked>
    )
  }
  if (inline.type === 'inline_math')
    return <MathMarkup key={inline.node_id} value={inline.value} displayMode={false} />
  if (inline.type === 'soft_break') return ' '
  if (inline.type === 'hard_break') return <br key={inline.node_id} />

  if (inline.type === 'evidence_value') {
    const evidence = context.evidenceById.get(inline.evidence_id)
    if (!evidence) throw new ProtocolViolation(`Unknown evidence "${inline.evidence_id}"`)
    const assessment = context.assessmentByClaimId.get(inline.claim_id)
    const isVerifying =
      context.postHocVerificationPending && context.verifyingEvidenceIds.has(evidence.evidence_id)
    const wasPostHocChecked = context.postHocCheckedEvidenceIds.has(evidence.evidence_id)
    const wasPostHocVerified = context.postHocVerifiedEvidenceIds.has(evidence.evidence_id)
    const displayLabel = evidenceDisplayLabel(evidence)
    return (
      <Marked key={inline.node_id} marks={inline.marks}>
        <EvidencePopover
          evidence={[evidence]}
          context={context}
          sentence={
            context.attribution.claims.find((claim) => claim.claim_id === inline.claim_id)
              ?.claim_text ?? displayLabel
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
              value={evidence.display_value}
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
  const evidenceIds = Array.from(
    new Set(
      group.edge_ids.flatMap((edgeId) => {
        const edge = context.attribution.edges.find((candidate) => candidate.edge_id === edgeId)
        if (!edge) throw new ProtocolViolation(`Unknown citation edge "${edgeId}"`)
        return edge.bindings.map((binding) => binding.evidence_id)
      })
    )
  )
  const evidence = evidenceIds.map((evidenceId) => {
    const item = context.evidenceById.get(evidenceId)
    if (!item) throw new ProtocolViolation(`Unknown evidence "${evidenceId}"`)
    return item
  })
  return (
    <EvidencePopover
      key={inline.node_id}
      evidence={evidence}
      context={context}
      sentence={sentenceSpan.quote}
      label={`Inspect ${evidence.length} ${evidence.length === 1 ? 'evidence item' : 'evidence items'}`}
      title="Evidence for this sentence"
      allowInitialOpen={false}
    >
      <sup className="ml-1 mr-0.5 inline-flex size-4 shrink-0 cursor-pointer items-center justify-center rounded-full bg-zinc-100 p-0 text-[10px] font-medium leading-none tabular-nums text-zinc-500 transition-[background-color,color] duration-150 ease-out hover:bg-zinc-900 hover:text-white">
        {evidence.length === 1 ? '1' : evidence.length}
      </sup>
    </EvidencePopover>
  )
}

const InlineSequence = ({
  inlines,
  context,
}: { inlines: InlineNode[]; context: RenderContext }) => (
  <>{inlines.map((inline) => renderInline(inline, context))}</>
)

const JsonArtifact = ({ artifact }: { artifact: ArtifactPayload }) => (
  <pre className="my-5 max-h-[32rem] overflow-auto rounded-xl border border-zinc-200 bg-zinc-950 p-4 font-mono text-[11px] leading-5 text-zinc-100">
    {JSON.stringify(artifact.data, null, 2)}
  </pre>
)

const Artifact = ({ artifact }: { artifact: ArtifactPayload }) => {
  if (
    artifact.kind === 'table' &&
    artifact.data &&
    typeof artifact.data === 'object' &&
    !Array.isArray(artifact.data)
  ) {
    const data = artifact.data as Record<string, unknown>
    const columns = Array.isArray(data.columns)
      ? data.columns.filter(
          (column): column is Record<string, unknown> =>
            !!column && typeof column === 'object' && !Array.isArray(column)
        )
      : []
    const rows = Array.isArray(data.rows)
      ? data.rows.filter(
          (row): row is Record<string, unknown> =>
            !!row && typeof row === 'object' && !Array.isArray(row)
        )
      : []
    return (
      <figure className="my-6 overflow-hidden rounded-xl border border-zinc-200 bg-white">
        {artifact.title ? (
          <figcaption className="border-b border-zinc-200 px-4 py-3 text-[12px] font-medium text-zinc-800">
            {artifact.title}
          </figcaption>
        ) : null}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] border-collapse text-left">
            <thead className="bg-zinc-50">
              <tr>
                {columns.map((column) => (
                  <th
                    key={String(column.key)}
                    className="border-b border-zinc-200 px-4 py-2.5 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-500"
                  >
                    {String(column.label ?? column.key)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr
                  key={String(row.id ?? index)}
                  className="border-b border-zinc-100 last:border-0"
                >
                  {columns.map((column) => (
                    <td key={String(column.key)} className="px-4 py-3 text-[12px] text-zinc-800">
                      {String(row[String(column.key)] ?? '—')}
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
  if (typeof artifact.data === 'string') {
    return (
      <figure className="my-5 rounded-xl border border-zinc-200 bg-zinc-50 px-4 py-3">
        {artifact.title ? (
          <figcaption className="mb-2 text-[11px] font-medium text-zinc-500">
            {artifact.title}
          </figcaption>
        ) : null}
        <pre className="whitespace-pre-wrap font-[inherit] text-[13px] leading-6 text-zinc-800">
          {artifact.data}
        </pre>
      </figure>
    )
  }
  return <JsonArtifact artifact={artifact} />
}

const renderBlock = (block: AnswerBlock, context: RenderContext): ReactNode => {
  if (block.type === 'paragraph')
    return (
      <p key={block.block_id} className={answerPresentation.paragraph}>
        <InlineSequence inlines={block.inlines} context={context} />
      </p>
    )
  if (block.type === 'heading') {
    const contents = <InlineSequence inlines={block.inlines} context={context} />
    if (block.level === 1)
      return (
        <h1 key={block.block_id} className={answerPresentation.heading1}>
          {contents}
        </h1>
      )
    if (block.level === 2)
      return (
        <h2 key={block.block_id} className={answerPresentation.heading2}>
          {contents}
        </h2>
      )
    if (block.level === 3)
      return (
        <h3 key={block.block_id} className={answerPresentation.heading3}>
          {contents}
        </h3>
      )
    return (
      <h4 key={block.block_id} className={answerPresentation.heading4}>
        {contents}
      </h4>
    )
  }
  if (block.type === 'code_block')
    return (
      <pre key={block.block_id} className={answerPresentation.codeBlock}>
        <code data-language={block.language ?? undefined}>{block.value}</code>
      </pre>
    )
  if (block.type === 'math_block')
    return <MathMarkup key={block.block_id} value={block.value} displayMode />
  if (block.type === 'thematic_break')
    return <hr key={block.block_id} className={answerPresentation.thematicBreak} />
  if (block.type === 'notice')
    return (
      <aside
        key={block.block_id}
        className={cn(
          'my-5 rounded-r-lg border-l-2 px-4 py-3 text-[13px] leading-6',
          block.tone === 'error'
            ? 'border-red-500 bg-red-50 text-red-900'
            : block.tone === 'warning'
              ? 'border-amber-500 bg-amber-50 text-amber-950'
              : 'border-zinc-400 bg-zinc-50 text-zinc-800'
        )}
      >
        <InlineSequence inlines={block.inlines} context={context} />
      </aside>
    )
  if (block.type === 'blockquote')
    return (
      <blockquote key={block.block_id} className={answerPresentation.blockquote}>
        {block.blocks.map((child) => renderBlock(child, context))}
      </blockquote>
    )
  if (block.type === 'list') {
    const Tag = block.ordered ? 'ol' : 'ul'
    return (
      <Tag
        key={block.block_id}
        start={block.ordered ? (block.start ?? undefined) : undefined}
        className={cn(answerPresentation.list, block.ordered ? 'list-decimal' : 'list-disc')}
      >
        {block.items.map((item) => (
          <li key={item.item_id} className={answerPresentation.listItem}>
            {item.blocks.map((child) => renderBlock(child, context))}
          </li>
        ))}
      </Tag>
    )
  }
  if (block.type === 'table')
    return (
      <div key={block.block_id} className={answerPresentation.tableViewport}>
        <table className={answerPresentation.table}>
          <thead>
            <tr className={answerPresentation.tableHeadRow}>
              {block.header.map((cell) => (
                <th key={cell.cell_id} className={answerPresentation.tableHeadCell}>
                  <InlineSequence inlines={cell.inlines} context={context} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.rows.map((row, rowIndex) => (
              <tr
                key={`${block.block_id}-row-${rowIndex}`}
                className={answerPresentation.tableBodyRow}
              >
                {row.map((cell) => (
                  <td key={cell.cell_id} className={answerPresentation.tableBodyCell}>
                    <InlineSequence inlines={cell.inlines} context={context} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  if (block.type === 'artifact_ref') {
    const artifact = context.artifactsById.get(block.artifact_id)
    if (!artifact) throw new ProtocolViolation(`Unknown artifact "${block.artifact_id}"`)
    return (
      <section key={block.block_id} data-answer-artifact={block.artifact_id}>
        {context.renderArtifactRef?.(artifact) ?? <Artifact artifact={artifact} />}
      </section>
    )
  }
  const proposal = context.renderProposalRef?.(block.group_id)
  if (proposal === undefined || proposal === null)
    throw new ProtocolViolation(`Unknown proposal group "${block.group_id}"`)
  return (
    <section key={block.block_id} data-answer-proposal={block.group_id}>
      {proposal}
    </section>
  )
}

const NO_ARTIFACTS: ArtifactPayload[] = []

/**
 * Memoized: a completed answer never changes, but its parent row re-renders on
 * every stream tick of a *later* turn, and re-walking the block tree for each
 * past answer is what makes a long session feel slow.
 */
export const AttributedAnswerRenderer = memo(function AttributedAnswerRenderer({
  answer,
  artifacts = NO_ARTIFACTS,
  renderArtifactRef,
  renderProposalRef,
  onEvidenceSelect,
  postHocVerification,
  postHocVerificationPending = false,
  initialOpenEvidenceId,
  className,
  renderRoot = true,
}: AttributedAnswerRendererProps) {
  const parsed = useMemo<AttributedAnswer>(() => parseAttributedAnswer(answer), [answer])
  const verifyingEvidenceIds = useMemo(
    () => postHocVerifiableNumericEvidenceIds(parsed.attribution),
    [parsed.attribution]
  )
  const context = useMemo<RenderContext>(
    () => ({
      attribution: parsed.attribution,
      evidenceById: new Map(parsed.attribution.evidence.map((item) => [item.evidence_id, item])),
      assessmentByClaimId: new Map(
        parsed.attribution.assessments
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
    }),
    [
      artifacts,
      onEvidenceSelect,
      parsed.attribution,
      postHocVerification,
      postHocVerificationPending,
      initialOpenEvidenceId,
      renderArtifactRef,
      renderProposalRef,
      verifyingEvidenceIds,
    ]
  )

  if (parsed.document.visibility === 'transient') return null

  const content = parsed.document.blocks.map((block) => renderBlock(block, context))
  if (!renderRoot) return <>{content}</>

  return (
    <article
      className={cn('attributed-answer', answerPresentation.article, className)}
      data-answer-document={parsed.document.document_id}
      data-answer-revision={parsed.document.revision}
      data-posthoc-verification={postHocVerificationPending ? 'running' : undefined}
      aria-busy={postHocVerificationPending || undefined}
    >
      {content}
    </article>
  )
})

export const attributedAnswerFromParts = (
  document: AnswerDocument,
  attribution: AttributionGraphSnapshot
): AttributedAnswer => parseAttributedAnswer({ document, attribution })
