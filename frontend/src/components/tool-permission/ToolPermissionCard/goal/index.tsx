import { MoneyParts } from '@/components/common/MoneyParts'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountMentionPill } from '@/pages/ChatPage/mentions/AccountMentionPill'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { LinearGoalHealthStatus } from '@/components/goals/LinearGoalHealthStatus'
import type { GoalHealth } from '@/components/goals/api'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'
import { PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type React from 'react'
import type { ProposalItemView } from '../../proposals/types'
import { renderDraftInput } from '../shared/controls'
import { initialDraftValueForField } from '../shared/drafts'
import type { DraftValue, ProposalFieldConfig } from '../shared/types'
import {
  type GoalCardModel,
  type GoalFundingPlanProposalView,
  buildGoalCardModel,
  formatGoalValue,
  goalLabel,
} from './helpers'

type DefinitionModel = Extract<GoalCardModel, { mode: 'definition' }>
type LifecycleModel = Extract<GoalCardModel, { mode: 'lifecycle' }>
type BindingModel = Extract<GoalCardModel, { mode: 'binding' }>
type FundsModel = Extract<GoalCardModel, { mode: 'funds' }>
type ArchiveModel = Extract<GoalCardModel, { mode: 'archive' }>

function FundingPlanSummary({
  plan,
  fundingAccountName,
  fundingAccountId,
  fundingAccountNetwork,
  fundingAccountLast4,
}: {
  plan: GoalFundingPlanProposalView
  fundingAccountName: string | null
  fundingAccountId: string | null
  fundingAccountNetwork: string | null
  fundingAccountLast4: string | null
}) {
  return (
    <div className="rounded-xl bg-surface-soft px-4 py-3.5">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="vestry-type-normal text-muted-foreground">Target balance</p>
          <div className="vestry-type-normal mt-2 font-normal text-foreground">
            {plan.targetAmount === null ? (
              'Open-ended'
            ) : (
              <MoneyParts
                amount={plan.targetAmount}
                currency={plan.currency}
                options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              />
            )}
          </div>
        </div>
          <div className="min-w-0 text-right">
            <p className="vestry-type-normal text-muted-foreground">Funding account</p>
            <div className="vestry-type-normal mt-2">
              {fundingAccountId ? (
                <AccountMentionPill
                  mention={{
                    type: 'account',
                    id: fundingAccountId,
                    label_snapshot: fundingAccountName ?? 'Account',
                    card_network: fundingAccountNetwork,
                    card_last4: fundingAccountLast4,
                  }}
                />
              ) : (
                <span className="inline-flex items-center gap-1.5 text-subtle">
                  <span className="opacity-45 grayscale">
                    <AccountCardThumbnail account={{ id: 'no-account', name: '', card_network: 'generic' }} width={24} artId={null} />
                  </span>
                  {fundingAccountName ?? 'No account'}
                </span>
              )}
            </div>
          </div>
      </div>
    </div>
  )
}

type DefinitionDraft = {
  title?: string
  purpose?: string
  factors?: Record<string, unknown>[]
  funding_plan?: Record<string, unknown> | null
  [key: string]: unknown
}

const inlineEditClassName =
  'box-border h-7 rounded-md bg-transparent px-1.5 outline-none transition-[background-color,box-shadow] duration-150 ease-out hover:bg-background hover:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.08),0_1px_2px_-1px_rgba(0,0,0,calc(0.06*var(--shadow-strength)))] focus:bg-background focus:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.12),0_0_0_3px_rgb(var(--surface-edge-rgb)/0.05)] disabled:opacity-50'

function DefinitionCard({
  model,
  draft,
  onDraftChange,
  disabled = false,
  status,
}: {
  model: DefinitionModel
  draft?: DefinitionDraft
  onDraftChange?: (next: DefinitionDraft) => void
  disabled?: boolean
  status?: React.ReactNode
}) {
  const isEditing = Boolean(draft && onDraftChange)
  const updateDraft = (patch: Partial<DefinitionDraft>) => {
    if (!draft || !onDraftChange) return
    onDraftChange({ ...draft, ...patch })
  }
  const updateFactor = (index: number, key: string, value: string) => {
    if (!draft || !onDraftChange) return
    const factors = [...(draft.factors ?? [])]
    factors[index] = { ...(factors[index] ?? {}), [key]: value }
    onDraftChange({ ...draft, factors })
  }

  return (
    <div className="space-y-8">
      <div>
        <div className={cn('flex min-w-0 items-start gap-4', !status && 'pr-9')}>
          {isEditing ? (
            <input
              aria-label="Goal title"
              value={draft?.title ?? ''}
              onChange={(event) => updateDraft({ title: event.target.value })}
              disabled={disabled}
              className={cn(
                inlineEditClassName,
                '-ml-1.5 min-w-0 flex-1 text-[20px] leading-6 font-bold tracking-[-0.02em] text-foreground'
              )}
            />
          ) : (
            <h3 title={model.title} className="min-w-0 flex-1 truncate text-[20px] leading-6 font-bold tracking-[-0.02em] text-foreground">
              {model.title}
            </h3>
          )}
          {status}
        </div>
        {isEditing ? (
          <input
            aria-label="Goal purpose"
            value={draft?.purpose ?? ''}
            onChange={(event) => updateDraft({ purpose: event.target.value })}
            disabled={disabled}
            className={cn(
              inlineEditClassName,
              'vestry-type-normal -ml-1.5 mt-3 w-full text-muted-foreground'
            )}
          />
        ) : model.purpose ? (
          <p className="vestry-type-normal mt-3 text-muted-foreground">{model.purpose}</p>
        ) : null}
      </div>

      {model.factors.length > 0 ? (
        <div>
          <div className="overflow-hidden rounded-xl bg-surface-soft">
            <div className="vestry-type-normal grid grid-cols-[minmax(0,1fr)_7.5rem_8.5rem] items-center gap-4 px-4 py-3 text-muted-foreground">
              <span>Factors</span>
              <span className="text-right">Current</span>
              <span className="text-right">Target</span>
            </div>
            {model.factors.map((factor, index) => (
              <div
                key={factor.key}
                className={cn(
                  'grid min-h-12 grid-cols-[minmax(0,1fr)_7.5rem_8.5rem] items-center gap-4 border-t border-border/60 px-4 py-3'
                )}
              >
                <div className="flex min-w-0 items-center gap-2">
                  {factor.enabled ? (
                    <LinearGoalHealthStatus
                      health={factor.health as GoalHealth}
                      showLabel={false}
                    />
                  ) : null}
                  {isEditing ? (
                    <input
                      aria-label={`${factor.label} factor name`}
                      value={String(draft?.factors?.[index]?.label ?? factor.label)}
                      onChange={(event) => updateFactor(index, 'label', event.target.value)}
                      disabled={disabled}
                      className={cn(
                        inlineEditClassName,
                        'vestry-type-normal min-w-0 flex-1 text-foreground'
                      )}
                    />
                  ) : (
                    <p className="vestry-type-normal truncate text-foreground">{factor.label}</p>
                  )}
                  {!factor.enabled ? (
                    <span className="vestry-type-xs rounded-full bg-surface-pressed/70 px-2 py-0.5 text-muted-foreground">
                      Off
                    </span>
                  ) : null}
                </div>
                <div className="vestry-type-normal whitespace-nowrap text-right font-normal text-foreground">
                  {factor.enabled ? (
                    formatGoalValue(factor.currentValue, factor.unit)
                  ) : (
                    <span className="text-subtle">Not assessed</span>
                  )}
                </div>
                <div className="vestry-type-normal whitespace-nowrap text-right font-normal text-foreground">
                  {factor.enabled ? (
                    <>
                      {isEditing ? (
                        <input
                          aria-label={`${factor.label} healthy boundary`}
                          inputMode="decimal"
                          value={String(draft?.factors?.[index]?.healthy_boundary ?? '')}
                          onChange={(event) =>
                            updateFactor(index, 'healthy_boundary', event.target.value)
                          }
                          disabled={disabled}
                          className={cn(
                            inlineEditClassName,
                            'vestry-type-normal ml-0.5 w-20 text-right text-foreground'
                          )}
                        />
                      ) : (
                        formatGoalValue(factor.healthyBoundary, factor.unit)
                      )}
                    </>
                  ) : (
                    <span className="text-subtle">—</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : model.fundingPlan ? (
        <p className="rounded-xl bg-surface-soft px-3 py-2 text-xs text-muted-foreground">
          Funding-only Goal. No factor health applies.
        </p>
      ) : null}

      {model.fundingPlan ? (
        isEditing ? (
          <div className="rounded-xl bg-surface-soft px-4 py-3.5">
            <div className="flex items-center justify-between gap-4">
              <p className="vestry-type-normal text-foreground">Target balance</p>
              <div className="flex shrink-0 items-center gap-2">
                <input
                  aria-label="Goal target balance"
                  inputMode="decimal"
                  value={String(draft?.funding_plan?.target_amount ?? '')}
                  onChange={(event) =>
                    updateDraft({
                      funding_plan: {
                        ...(draft?.funding_plan ?? {}),
                        target_amount: event.target.value,
                      },
                    })
                  }
                  disabled={disabled}
                  className={cn(
                    inlineEditClassName,
                    'vestry-type-normal w-28 text-right font-normal text-foreground'
                  )}
                />
                <span className="vestry-type-small text-subtle">
                  {String(draft?.funding_plan?.currency ?? model.fundingPlan.currency)}
                </span>
              </div>
            </div>
          </div>
        ) : (
          <FundingPlanSummary
            plan={model.fundingPlan}
            fundingAccountName={model.fundingAccountName}
            fundingAccountId={model.fundingAccountId}
            fundingAccountNetwork={model.fundingAccountNetwork}
            fundingAccountLast4={model.fundingAccountLast4}
          />
        )
      ) : null}
    </div>
  )
}

function LifecycleCard({ model }: { model: LifecycleModel }) {
  return (
    <div>
      <p className="text-[11px] font-medium text-subtle">Goal lifecycle transition</p>
      <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-foreground">{model.title}</h3>
      <div className="mt-5 flex items-center gap-3 rounded-xl bg-surface-soft px-4 py-4 text-sm">
        <span className="capitalize text-muted-foreground">{goalLabel(model.fromState)}</span>
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="text-disabled"
          aria-hidden
        />
        <span className="font-medium capitalize text-foreground">
          {goalLabel(model.lifecycleState)}
        </span>
      </div>
      {model.reason ? <p className="mt-3 text-sm leading-6 text-secondary-text">{model.reason}</p> : null}
    </div>
  )
}

function BindingCard({ model }: { model: BindingModel }) {
  const selectedAccount =
    model.action === 'unbind'
      ? 'No funding account'
      : (model.selectedAccountName ??
        model.selectedAccountId ??
        (model.fundingMode === 'virtual' ? 'New virtual Goal account' : 'Account unavailable'))
  return (
    <div className="space-y-5">
      <div>
        <p className="text-[11px] font-medium text-subtle">
          Goal funding binding · {model.action}
          {model.goalId ? ` · ${model.goalId}` : ''}
        </p>
        <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-foreground">{model.title}</h3>
        <p className="mt-2 text-xs text-muted-foreground">
          {[
            model.expectedLifecycleState && goalLabel(model.expectedLifecycleState),
            model.expectedDefinitionRevisionId &&
              `Definition ${model.expectedDefinitionRevisionId}`,
            model.expectedFundingBindingRevision !== null &&
              `Expected binding ${model.expectedFundingBindingRevision}`,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </div>
      <div className="grid gap-4 rounded-xl border border-border px-4 py-4 sm:grid-cols-2">
        <div>
          <p className="text-[11px] font-medium text-subtle">
            {model.stateTiming === 'after_approval'
              ? 'Funding state after approval'
              : 'Funding state before approval'}
          </p>
          <p className="mt-1 text-sm font-medium text-foreground">
            {model.currentBindingRevision === null
              ? 'Unbound'
              : `Binding revision ${model.currentBindingRevision}`}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            Plan currency {model.planCurrency ?? 'unavailable'}
          </p>
          <p className="mt-2 text-sm tabular-nums text-strong">
            {model.stateTiming === 'after_approval' && model.currentBindingRevision === null
              ? 'No Goal funding balance'
              : `Balance ${formatGoalValue(model.currentFundingAmount, model.planCurrency)}`}
          </p>
        </div>
        <div className="sm:text-right">
          <p className="text-[11px] font-medium text-subtle">
            {model.stateTiming === 'after_approval' ? 'Applied binding' : 'Selected binding'}
          </p>
          <p className="mt-1 text-sm font-medium text-foreground">{selectedAccount}</p>
          {model.selectedAccountId && model.selectedAccountId !== model.selectedAccountName ? (
            <p className="mt-1 break-all text-[11px] text-subtle">{model.selectedAccountId}</p>
          ) : null}
          <p className="mt-1 text-xs capitalize text-muted-foreground">
            {[model.fundingMode && goalLabel(model.fundingMode), model.selectedAccountCurrency]
              .filter(Boolean)
              .join(' · ') || 'Binding will be removed'}
          </p>
        </div>
      </div>
      {model.blockers.length > 0 ? (
        <div
          role="alert"
          className="space-y-1 rounded-xl bg-rose-soft px-4 py-3 text-xs text-rose-ink"
        >
          {model.blockers.map((blocker) => (
            <p key={blocker}>{blocker}</p>
          ))}
        </div>
      ) : !model.canExecute ? (
        <p role="alert" className="text-xs text-rose-ink">
          This binding command cannot execute against the frozen Goal state.
        </p>
      ) : null}
      {model.reason ? <p className="text-sm leading-6 text-secondary-text">{model.reason}</p> : null}
    </div>
  )
}

function AccountIdentity({ label, name, id }: { label: string; name: string; id: string | null }) {
  return (
    <div>
      <p className="text-[11px] text-subtle">{label}</p>
      <p className="mt-1 text-sm font-medium text-foreground">{name}</p>
      {id ? <p className="mt-1 break-all text-[11px] text-subtle">{id}</p> : null}
    </div>
  )
}

function FundsCard({ model }: { model: FundsModel }) {
  const { funds } = model
  const destinationAmount =
    funds.settledAmount ??
    (funds.sourceCurrency === funds.destinationCurrency ? funds.amount : null)
  const fundingCurrency =
    funds.direction === 'contribution' ? funds.destinationCurrency : funds.sourceCurrency
  return (
    <div>
      <p className="text-[11px] font-medium text-subtle">
        Goal funding · {funds.direction}
        {model.goalId ? ` · ${model.goalId}` : ''}
      </p>
      <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-foreground">{funds.title}</h3>
      <p className="mt-2 text-xs text-muted-foreground">
        {[
          funds.lifecycleState && goalLabel(funds.lifecycleState),
          funds.definitionRevisionId && `Definition ${funds.definitionRevisionId}`,
          funds.bindingRevision !== null && `Binding revision ${funds.bindingRevision}`,
        ]
          .filter(Boolean)
          .join(' · ')}
      </p>
      {funds.fundingAccountId || funds.fundingAmount !== null ? (
        <div className="mt-4 flex flex-wrap items-baseline justify-between gap-3 rounded-xl border border-border px-4 py-3 text-xs">
          <span className="break-all text-muted-foreground">
            Funding account {funds.fundingAccountId ?? '—'}
          </span>
          <span className="font-medium tabular-nums text-foreground">
            Balance {formatGoalValue(funds.fundingAmount, fundingCurrency)}
          </span>
        </div>
      ) : null}
      <div className="mt-5 grid gap-3 rounded-xl bg-surface-soft px-4 py-4 sm:grid-cols-[1fr_auto_1fr] sm:items-center">
        <div>
          <AccountIdentity label="From" name={funds.source} id={funds.sourceId} />
          <p className="mt-2 text-sm tabular-nums text-secondary-text">
            {formatGoalValue(funds.amount, funds.sourceCurrency)}
          </p>
          {funds.sourceAvailableBalance !== null ? (
            <p className="mt-1 text-[11px] text-subtle">
              Available {formatGoalValue(funds.sourceAvailableBalance, funds.sourceCurrency)}
            </p>
          ) : null}
        </div>
        <HugeiconsIcon
          icon={ArrowRight01Icon}
          size={14}
          strokeWidth={1.7}
          className="hidden text-disabled sm:block"
          aria-hidden
        />
        <div className="sm:text-right">
          <AccountIdentity label="To" name={funds.destination} id={funds.destinationId} />
          <p className="mt-2 text-sm tabular-nums text-secondary-text">
            {formatGoalValue(destinationAmount, funds.destinationCurrency)}
          </p>
        </div>
      </div>
      {funds.isCrossCurrency ? (
        <div className="mt-3 rounded-xl border border-border px-4 py-3 text-xs text-muted-foreground">
          <p className="font-medium text-strong">Frozen system quote</p>
          <p className="mt-1">
            {funds.systemFxRate !== null
              ? `1 ${funds.sourceCurrency ?? ''} = ${funds.systemFxRate} ${funds.destinationCurrency ?? ''}`
              : 'Rate unavailable'}
            {funds.systemSettledAmount !== null
              ? ` · ${formatGoalValue(funds.systemSettledAmount, funds.destinationCurrency)}`
              : ''}
          </p>
          <p className="mt-1">
            {[funds.quoteDate, funds.rateSource, funds.settlementSource]
              .filter(Boolean)
              .join(' · ')}
          </p>
          {funds.requiresSettlementConfirmation ? (
            <p className="mt-2 font-medium text-amber-ink">Settlement confirmation required</p>
          ) : null}
        </div>
      ) : null}
      {funds.executedRate !== null || funds.feeAmount !== null ? (
        <p className="mt-3 text-xs text-muted-foreground">
          {funds.executedRate !== null
            ? `Approved FX rate 1 ${funds.sourceCurrency ?? ''} = ${funds.executedRate} ${funds.destinationCurrency ?? ''}`
            : ''}
          {funds.executedRate !== null && funds.feeAmount !== null ? ' · ' : ''}
          {funds.feeAmount !== null
            ? `Fee ${formatGoalValue(funds.feeAmount, funds.feeCurrency ?? funds.sourceCurrency)}`
            : ''}
        </p>
      ) : null}
    </div>
  )
}

function ArchiveCard({ model }: { model: ArchiveModel }) {
  return (
    <div className="space-y-5">
      <div>
        <p className="text-[11px] font-medium text-subtle">
          Goal archive{model.goalId ? ` · ${model.goalId}` : ''}
        </p>
        <h3 className="mt-1.5 text-xl font-semibold tracking-tight text-foreground">{model.title}</h3>
        <p className="mt-2 text-xs text-muted-foreground">
          {[
            model.lifecycleState && goalLabel(model.lifecycleState),
            model.definitionRevisionId && `Definition ${model.definitionRevisionId}`,
            model.bindingRevision !== null && `Binding revision ${model.bindingRevision}`,
            model.quoteDate,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </div>
      <div className="rounded-xl border border-border px-4 py-3 text-xs">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <div>
            <p className="text-[11px] font-medium text-subtle">Funding binding</p>
            <p className="mt-1 capitalize text-strong">{goalLabel(model.fundingMode)}</p>
          </div>
          <p className="font-medium tabular-nums text-foreground">
            {formatGoalValue(model.currentAmount, model.currency)}
          </p>
        </div>
        {model.fundingAccountId ? (
          <p className="mt-2 break-all text-[11px] text-subtle">{model.fundingAccountId}</p>
        ) : null}
      </div>
      {model.blockers.length > 0 ? (
        <div role="alert" className="rounded-xl bg-rose-soft px-4 py-3 text-xs text-rose-ink">
          {model.blockers.map((blocker) => (
            <p key={blocker}>{blocker}</p>
          ))}
        </div>
      ) : null}
      <div className="space-y-3">
        <p className="text-[11px] font-medium text-subtle">Return legs</p>
        {model.returnLegs.length === 0 ? (
          <p className="rounded-xl bg-surface-soft px-4 py-3 text-xs text-muted-foreground">
            No funds need to be returned.
          </p>
        ) : (
          model.returnLegs.map((leg) => (
            <div key={leg.sourceId} className="rounded-xl border border-border px-4 py-4">
              <div className="grid gap-3 sm:grid-cols-[1fr_auto_1fr] sm:items-center">
                <div>
                  <AccountIdentity
                    label="Funding source"
                    name={leg.originalAccountName}
                    id={leg.originalAccountId}
                  />
                  <p className="mt-2 text-sm tabular-nums text-secondary-text">
                    {formatGoalValue(leg.sourceAmount, leg.sourceCurrency)}
                  </p>
                  <p className="mt-1 break-all text-[11px] text-subtle">{leg.sourceId}</p>
                </div>
                <HugeiconsIcon
                  icon={ArrowRight01Icon}
                  size={14}
                  strokeWidth={1.7}
                  className="hidden text-disabled sm:block"
                  aria-hidden
                />
                <div className="sm:text-right">
                  <AccountIdentity
                    label="To"
                    name={
                      leg.destinationAccountName ??
                      (leg.requiresReplacement ? 'Replacement required' : 'Destination unavailable')
                    }
                    id={leg.destinationAccountId}
                  />
                  <p className="mt-2 text-sm tabular-nums text-secondary-text">
                    {formatGoalValue(
                      leg.settledAmount ?? leg.estimatedSettledAmount,
                      leg.destinationCurrency
                    )}
                  </p>
                </div>
              </div>
              {leg.isCrossCurrency ? (
                <div className="mt-3 border-t border-border-soft pt-3 text-xs text-muted-foreground">
                  <p>
                    System quote 1 {leg.sourceCurrency ?? ''} = {leg.systemFxRate ?? '—'}{' '}
                    {leg.destinationCurrency ?? ''}
                    {leg.estimatedSettledAmount !== null
                      ? ` · ${formatGoalValue(leg.estimatedSettledAmount, leg.destinationCurrency)}`
                      : ''}
                  </p>
                  {leg.executedRate !== null || leg.settledAmount !== null ? (
                    <p className="mt-1">
                      Approved settlement{' '}
                      {formatGoalValue(leg.settledAmount, leg.destinationCurrency)}
                      {leg.executedRate !== null ? ` · FX rate ${leg.executedRate}` : ''}
                      {leg.settlementSource ? ` · ${leg.settlementSource}` : ''}
                    </p>
                  ) : null}
                  {leg.requiresSettlementConfirmation ? (
                    <p className="mt-2 font-medium text-amber-ink">
                      Settlement confirmation required
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>
          ))
        )}
      </div>
      {!model.canArchive && model.blockers.length === 0 ? (
        <p role="alert" className="text-xs text-rose-ink">
          This Goal cannot be archived with the current funding state.
        </p>
      ) : null}
    </div>
  )
}

export const renderGoalCard = (
  item: ProposalItemView,
  isEditing: boolean,
  editableFields: readonly ProposalFieldConfig[],
  draftValues: Record<string, DraftValue>,
  setDraftValues: React.Dispatch<React.SetStateAction<Record<string, DraftValue>>>,
  startEdit: (item: ProposalItemView) => void,
  cancelEdit: () => void,
  saveEdit: (item: ProposalItemView) => Promise<void>,
  savingEdit: boolean,
  canEdit: boolean,
  status?: React.ReactNode
) => {
  const model = buildGoalCardModel(item)
  const definitionField = editableFields.find((field) => field.key === 'definition')
  const definitionDraftValue = definitionField
    ? (draftValues.definition ?? initialDraftValueForField(item, definitionField))
    : null
  let definitionDraft: DefinitionDraft | undefined
  if (isEditing && model.mode === 'definition' && typeof definitionDraftValue === 'string') {
    try {
      definitionDraft = JSON.parse(definitionDraftValue) as DefinitionDraft
    } catch {
      definitionDraft = undefined
    }
  }
  const updateDefinitionDraft = (next: DefinitionDraft) => {
    setDraftValues((current) => ({ ...current, definition: JSON.stringify(next, null, 2) }))
  }

  if (isEditing && model.mode !== 'definition') {
    return (
      <div className="space-y-5">
        <div>
          <p className="text-[11px] font-medium text-subtle">Edit proposal</p>
          <h3 className="mt-1.5 text-lg font-semibold text-foreground">
            {item.current_revision.summary}
          </h3>
        </div>
        <div className="grid gap-4">
          {editableFields.map((field) => {
            const value = draftValues[field.key] ?? initialDraftValueForField(item, field)
            return (
              <div key={field.key} className="space-y-1.5">
                <span className="text-xs font-medium text-secondary-text">{field.label}</span>
                {renderDraftInput(
                  field,
                  value,
                  (next) => setDraftValues((current) => ({ ...current, [field.key]: next })),
                  savingEdit
                )}
              </div>
            )
          })}
        </div>
        <div className="flex justify-end gap-2 border-t border-border-soft pt-4">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={cancelEdit}
            disabled={savingEdit}
          >
            Cancel
          </Button>
          <Button type="button" size="sm" onClick={() => void saveEdit(item)} disabled={savingEdit}>
            Save changes
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div className="relative">
      {model.mode !== 'definition' && status ? (
        <div className="mb-4 flex justify-end">{status}</div>
      ) : null}
      {model.mode === 'definition' ? (
        <>
          <DefinitionCard
            model={model}
            draft={definitionDraft}
            onDraftChange={definitionDraft ? updateDefinitionDraft : undefined}
            disabled={savingEdit}
            status={status}
          />
          {isEditing ? (
            <div className="mt-5 flex justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={cancelEdit}
                disabled={savingEdit}
              >
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={() => void saveEdit(item)}
                disabled={savingEdit || !definitionDraft}
              >
                Save changes
              </Button>
            </div>
          ) : null}
        </>
      ) : null}
      {model.mode === 'lifecycle' ? <LifecycleCard model={model} /> : null}
      {model.mode === 'binding' ? <BindingCard model={model} /> : null}
      {model.mode === 'funds' ? <FundsCard model={model} /> : null}
      {model.mode === 'archive' ? <ArchiveCard model={model} /> : null}
      {model.mode === 'unsupported' ? (
        <div role="alert" className="text-sm text-secondary-text">
          <p className="font-medium text-foreground">{model.title}</p>
          <p className="mt-1">Unsupported Goal command: {model.actionType}</p>
        </div>
      ) : null}
      {item.status === 'pending' && canEdit && editableFields.length > 0 && !isEditing ? (
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          className="absolute right-0 top-0 size-7 text-muted-foreground"
          aria-label="Edit Goal proposal"
          onClick={() => startEdit(item)}
        >
          <HugeiconsIcon icon={PencilEdit02Icon} size={13} strokeWidth={1.7} aria-hidden />
        </Button>
      ) : null}
    </div>
  )
}
