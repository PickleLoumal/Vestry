import { cn } from '@/lib/utils'
import { Delete02Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { OnboardingDraft, OnboardingStep } from './types'

interface OnboardingDraftCardProps {
  step: OnboardingStep
  draft: OnboardingDraft
  onChange: (draft: OnboardingDraft) => void
  disabled?: boolean
  className?: string
  categoryOptions?: Array<{ id: string; name: string }>
}

const fieldClassName =
  'h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-[13px] text-zinc-900 outline-none transition-colors placeholder:text-zinc-400 focus:border-zinc-400 disabled:bg-zinc-50 disabled:text-zinc-400'
const textAreaClassName =
  'min-h-20 w-full resize-y rounded-lg border border-zinc-200 bg-white px-3 py-2 text-[13px] leading-5 text-zinc-900 outline-none transition-colors placeholder:text-zinc-400 focus:border-zinc-400 disabled:bg-zinc-50 disabled:text-zinc-400'

function recordArray(value: unknown): OnboardingDraft[] {
  return Array.isArray(value)
    ? value.filter((item): item is OnboardingDraft => Boolean(item && typeof item === 'object'))
    : []
}

function recordValue(value: unknown): OnboardingDraft {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as OnboardingDraft)
    : {}
}

function ProfileGoalsDraftEditor({
  draft,
  onChange,
  disabled,
}: Pick<OnboardingDraftCardProps, 'draft' | 'onChange' | 'disabled'>) {
  const preferences = recordValue(draft.preferences)
  const goals = recordArray(draft.goals)
  const updatePreference = (patch: OnboardingDraft) => {
    onChange({ ...draft, preferences: { ...preferences, ...patch } })
  }
  const updateGoal = (index: number, patch: OnboardingDraft) => {
    onChange({
      ...draft,
      goals: goals.map((goal, goalIndex) => (goalIndex === index ? { ...goal, ...patch } : goal)),
    })
  }

  return (
    <div className="space-y-5">
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-[11px] font-medium text-zinc-500">Language</span>
          <input
            aria-label="Conversation language"
            className={fieldClassName}
            value={typeof preferences.language === 'string' ? preferences.language : ''}
            disabled={disabled}
            onChange={(event) => updatePreference({ language: event.target.value })}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-[11px] font-medium text-zinc-500">Tone</span>
          <select
            aria-label="Conversation tone"
            className={fieldClassName}
            value={typeof preferences.tone === 'string' ? preferences.tone : 'balanced'}
            disabled={disabled}
            onChange={(event) => updatePreference({ tone: event.target.value })}
          >
            <option value="concise">Concise</option>
            <option value="balanced">Balanced</option>
            <option value="coach">Coach</option>
          </select>
        </label>
        <label className="space-y-1.5 sm:col-span-2">
          <span className="text-[11px] font-medium text-zinc-500">Working preferences</span>
          <textarea
            aria-label="Working preferences"
            className={textAreaClassName}
            placeholder="For example: lead with the recommendation, then show the numbers."
            value={typeof preferences.notes === 'string' ? preferences.notes : ''}
            disabled={disabled}
            onChange={(event) => updatePreference({ notes: event.target.value })}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-[11px] font-medium text-zinc-500">Explanation depth</span>
          <select
            aria-label="Explanation depth"
            className={fieldClassName}
            value={
              typeof preferences.explanation_depth === 'string'
                ? preferences.explanation_depth
                : 'standard'
            }
            disabled={disabled}
            onChange={(event) => updatePreference({ explanation_depth: event.target.value })}
          >
            <option value="brief">Brief</option>
            <option value="standard">Standard</option>
            <option value="deep">Deep</option>
          </select>
        </label>
        <label className="space-y-1.5">
          <span className="text-[11px] font-medium text-zinc-500">Risk posture</span>
          <select
            aria-label="Risk posture"
            className={fieldClassName}
            value={
              typeof preferences.risk_posture === 'string' ? preferences.risk_posture : 'balanced'
            }
            disabled={disabled}
            onChange={(event) => updatePreference({ risk_posture: event.target.value })}
          >
            <option value="conservative">Conservative</option>
            <option value="balanced">Balanced</option>
            <option value="growth">Growth</option>
          </select>
        </label>
      </div>

      <div className="space-y-3 border-t border-zinc-100 pt-4">
        {goals.map((goal, index) => {
          const metric = recordValue(goal.primary_metric)
          return (
            <div
              key={String(goal.draft_id ?? index)}
              className="rounded-xl border border-zinc-200/80 bg-zinc-50/60 p-3"
            >
              <div className="mb-2 flex items-center justify-between gap-3">
                <span className="text-[11px] font-medium text-zinc-400">Goal {index + 1}</span>
                <button
                  type="button"
                  className="inline-flex size-7 items-center justify-center rounded-md text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700 disabled:pointer-events-none disabled:opacity-40"
                  aria-label={`Delete goal ${index + 1}`}
                  disabled={disabled}
                  onClick={() =>
                    onChange({
                      ...draft,
                      goals: goals.filter((_, goalIndex) => goalIndex !== index),
                    })
                  }
                >
                  <HugeiconsIcon icon={Delete02Icon} size={13} strokeWidth={1.7} aria-hidden />
                </button>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <label className="space-y-1.5 sm:col-span-2">
                  <span className="text-[11px] font-medium text-zinc-500">Goal</span>
                  <input
                    aria-label={`Goal title ${index + 1}`}
                    className={fieldClassName}
                    value={typeof goal.title === 'string' ? goal.title : ''}
                    disabled={disabled}
                    onChange={(event) => updateGoal(index, { title: event.target.value })}
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Priority</span>
                  <select
                    aria-label={`Goal priority ${index + 1}`}
                    className={fieldClassName}
                    value={typeof goal.priority === 'string' ? goal.priority : 'standard'}
                    disabled={disabled}
                    onChange={(event) => updateGoal(index, { priority: event.target.value })}
                  >
                    <option value="critical">Critical</option>
                    <option value="standard">Standard</option>
                    <option value="aspirational">Aspirational</option>
                  </select>
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Target</span>
                  <input
                    aria-label={`Goal target ${index + 1}`}
                    className={fieldClassName}
                    type="number"
                    inputMode="decimal"
                    value={typeof metric.target_value === 'number' ? metric.target_value : ''}
                    disabled={disabled}
                    onChange={(event) =>
                      updateGoal(index, {
                        primary_metric: {
                          ...metric,
                          target_value: Number(event.target.value),
                        },
                      })
                    }
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Unit</span>
                  <input
                    aria-label={`Goal unit ${index + 1}`}
                    className={fieldClassName}
                    value={typeof metric.unit === 'string' ? metric.unit : ''}
                    disabled={disabled}
                    onChange={(event) =>
                      updateGoal(index, {
                        primary_metric: { ...metric, unit: event.target.value },
                      })
                    }
                  />
                </label>
                <label className="space-y-1.5 sm:col-span-2">
                  <span className="text-[11px] font-medium text-zinc-500">Target date</span>
                  <input
                    aria-label={`Goal target date ${index + 1}`}
                    className={fieldClassName}
                    type="date"
                    value={typeof goal.target_date === 'string' ? goal.target_date : ''}
                    disabled={disabled}
                    onChange={(event) => updateGoal(index, { target_date: event.target.value })}
                  />
                </label>
              </div>
            </div>
          )
        })}
        <button
          type="button"
          className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 text-[12px] font-medium text-zinc-600 transition-colors hover:border-zinc-300 hover:text-zinc-900 disabled:pointer-events-none disabled:opacity-50"
          disabled={disabled || goals.length >= 3}
          onClick={() =>
            onChange({
              ...draft,
              goals: [
                ...goals,
                {
                  draft_id: crypto.randomUUID(),
                  title: 'New goal',
                  priority: 'standard',
                  primary_metric: {
                    metric_id: 'custom_goal',
                    operator: 'gte',
                    target_value: 0,
                  },
                },
              ],
            })
          }
        >
          <HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} aria-hidden />
          Add goal
        </button>
      </div>
    </div>
  )
}

function AccountsDraftEditor({
  draft,
  onChange,
  disabled,
}: Pick<OnboardingDraftCardProps, 'draft' | 'onChange' | 'disabled'>) {
  const accounts = recordArray(draft.accounts)
  const updateAccount = (index: number, patch: OnboardingDraft) => {
    onChange({
      ...draft,
      accounts: accounts.map((account, accountIndex) =>
        accountIndex === index ? { ...account, ...patch } : account
      ),
    })
  }
  const liabilitySubtypes = new Set(['credit_card', 'loan', 'line_of_credit'])

  return (
    <div className="space-y-4">
      <label className="block space-y-1.5">
        <span className="text-[11px] font-medium text-zinc-500">Reporting currency</span>
        <input
          aria-label="Reporting currency"
          className={fieldClassName}
          value={typeof draft.reporting_currency === 'string' ? draft.reporting_currency : ''}
          disabled={disabled}
          onChange={(event) =>
            onChange({ ...draft, reporting_currency: event.target.value.toUpperCase() })
          }
        />
      </label>

      <div className="space-y-3">
        {accounts.map((account, index) => {
          const subtype = typeof account.subtype === 'string' ? account.subtype : ''
          const creditCard = recordValue(account.credit_card)
          const isCreditCard = subtype === 'credit_card'
          const isLiabilitySubtype = liabilitySubtypes.has(subtype)
          const updateCreditCard = (patch: OnboardingDraft) => {
            updateAccount(index, { credit_card: { ...creditCard, ...patch } })
          }
          return (
            <div
              key={String(account.draft_id ?? index)}
              className="rounded-xl border border-zinc-200/80 bg-zinc-50/60 p-3"
            >
              <div className="mb-2 flex items-center justify-between gap-3">
                <span className="text-[11px] font-medium text-zinc-400">Account {index + 1}</span>
                <button
                  type="button"
                  className="inline-flex size-7 items-center justify-center rounded-md text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700 disabled:pointer-events-none disabled:opacity-40"
                  aria-label={`Delete account ${index + 1}`}
                  disabled={disabled}
                  onClick={() =>
                    onChange({
                      ...draft,
                      accounts: accounts.filter((_, accountIndex) => accountIndex !== index),
                    })
                  }
                >
                  <HugeiconsIcon icon={Delete02Icon} size={13} strokeWidth={1.7} aria-hidden />
                </button>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <label className="space-y-1.5 sm:col-span-2">
                  <span className="text-[11px] font-medium text-zinc-500">Account name</span>
                  <input
                    aria-label={`Account name ${index + 1}`}
                    className={fieldClassName}
                    value={typeof account.name === 'string' ? account.name : ''}
                    disabled={disabled}
                    onChange={(event) => updateAccount(index, { name: event.target.value })}
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Type</span>
                  <select
                    aria-label={`Account type ${index + 1}`}
                    className={fieldClassName}
                    value={
                      isLiabilitySubtype || account.account_type === 'liability'
                        ? 'liability'
                        : 'asset'
                    }
                    disabled={disabled || isLiabilitySubtype}
                    onChange={(event) => updateAccount(index, { account_type: event.target.value })}
                  >
                    <option value="asset">Asset</option>
                    <option value="liability">Liability</option>
                  </select>
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Opening balance</span>
                  <input
                    aria-label={`Opening balance ${index + 1}`}
                    className={fieldClassName}
                    type="number"
                    inputMode="decimal"
                    value={
                      typeof account.opening_balance === 'number' ? account.opening_balance : ''
                    }
                    disabled={disabled}
                    onChange={(event) =>
                      updateAccount(index, { opening_balance: Number(event.target.value) })
                    }
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Currency</span>
                  <input
                    aria-label={`Account currency ${index + 1}`}
                    className={fieldClassName}
                    value={typeof account.currency_code === 'string' ? account.currency_code : ''}
                    disabled={disabled}
                    onChange={(event) =>
                      updateAccount(index, { currency_code: event.target.value.toUpperCase() })
                    }
                  />
                </label>
                <label className="space-y-1.5">
                  <span className="text-[11px] font-medium text-zinc-500">Subtype</span>
                  <select
                    aria-label={`Account subtype ${index + 1}`}
                    className={fieldClassName}
                    value={subtype}
                    disabled={disabled}
                    onChange={(event) => {
                      const nextSubtype = event.target.value
                      updateAccount(index, {
                        subtype: nextSubtype || undefined,
                        ...(liabilitySubtypes.has(nextSubtype)
                          ? { account_type: 'liability' }
                          : {}),
                        ...(nextSubtype !== 'credit_card'
                          ? {
                              credit_card: undefined,
                              card_last4: undefined,
                              card_network: 'generic',
                            }
                          : {}),
                      })
                    }}
                  >
                    <option value="">Unspecified</option>
                    <option value="checking">Checking</option>
                    <option value="savings">Savings</option>
                    <option value="cash">Cash</option>
                    <option value="credit_card">Credit card</option>
                    <option value="loan">Loan</option>
                    <option value="line_of_credit">Line of credit</option>
                  </select>
                </label>
              </div>
              <label className="mt-3 flex items-center gap-2 text-[11px] font-medium text-zinc-600">
                <input
                  aria-label={`Include account ${index + 1} in net worth`}
                  type="checkbox"
                  className="size-3.5 rounded border-zinc-300 text-zinc-900 focus:ring-zinc-400"
                  checked={account.include_net_worth !== false}
                  disabled={disabled}
                  onChange={(event) =>
                    updateAccount(index, { include_net_worth: event.target.checked })
                  }
                />
                Include in net worth
              </label>

              {isCreditCard ? (
                <div className="mt-4 grid gap-2 border-t border-zinc-200/70 pt-4 sm:grid-cols-2">
                  <label className="space-y-1.5">
                    <span className="text-[11px] font-medium text-zinc-500">Card network</span>
                    <select
                      aria-label={`Card network ${index + 1}`}
                      className={fieldClassName}
                      value={
                        typeof account.card_network === 'string' ? account.card_network : 'generic'
                      }
                      disabled={disabled}
                      onChange={(event) =>
                        updateAccount(index, { card_network: event.target.value })
                      }
                    >
                      <option value="generic">Other</option>
                      <option value="visa">Visa</option>
                      <option value="mastercard">Mastercard</option>
                      <option value="unionpay">UnionPay</option>
                    </select>
                  </label>
                  <label className="space-y-1.5">
                    <span className="text-[11px] font-medium text-zinc-500">Last four digits</span>
                    <input
                      aria-label={`Card last four ${index + 1}`}
                      className={fieldClassName}
                      inputMode="numeric"
                      maxLength={4}
                      value={typeof account.card_last4 === 'string' ? account.card_last4 : ''}
                      disabled={disabled}
                      onChange={(event) =>
                        updateAccount(index, {
                          card_last4: event.target.value.replace(/\D/g, '').slice(0, 4),
                        })
                      }
                    />
                  </label>
                  <label className="space-y-1.5 sm:col-span-2">
                    <span className="text-[11px] font-medium text-zinc-500">Issuer</span>
                    <input
                      aria-label={`Card issuer ${index + 1}`}
                      className={fieldClassName}
                      value={typeof creditCard.issuer === 'string' ? creditCard.issuer : ''}
                      disabled={disabled}
                      onChange={(event) => updateCreditCard({ issuer: event.target.value })}
                    />
                  </label>
                  <label className="space-y-1.5">
                    <span className="text-[11px] font-medium text-zinc-500">Credit limit</span>
                    <input
                      aria-label={`Credit limit ${index + 1}`}
                      className={fieldClassName}
                      type="number"
                      inputMode="decimal"
                      min={0}
                      value={
                        typeof creditCard.credit_limit === 'number' ? creditCard.credit_limit : ''
                      }
                      disabled={disabled}
                      onChange={(event) =>
                        updateCreditCard({
                          credit_limit:
                            event.target.value === '' ? undefined : Number(event.target.value),
                        })
                      }
                    />
                  </label>
                  <label className="space-y-1.5">
                    <span className="text-[11px] font-medium text-zinc-500">Autopay</span>
                    <select
                      aria-label={`Card autopay ${index + 1}`}
                      className={fieldClassName}
                      value={
                        typeof creditCard.autopay_mode === 'string' ? creditCard.autopay_mode : ''
                      }
                      disabled={disabled}
                      onChange={(event) =>
                        updateCreditCard({ autopay_mode: event.target.value || undefined })
                      }
                    >
                      <option value="">Not set</option>
                      <option value="off">Off</option>
                      <option value="minimum_due">Minimum due</option>
                      <option value="statement_balance">Statement balance</option>
                      <option value="full_balance">Full balance</option>
                    </select>
                  </label>
                  <label className="space-y-1.5">
                    <span className="text-[11px] font-medium text-zinc-500">Statement day</span>
                    <input
                      aria-label={`Statement day ${index + 1}`}
                      className={fieldClassName}
                      type="number"
                      min={1}
                      max={31}
                      value={
                        typeof creditCard.statement_day === 'number' ? creditCard.statement_day : ''
                      }
                      disabled={disabled}
                      onChange={(event) =>
                        updateCreditCard({
                          statement_day:
                            event.target.value === '' ? undefined : Number(event.target.value),
                        })
                      }
                    />
                  </label>
                  <label className="space-y-1.5">
                    <span className="text-[11px] font-medium text-zinc-500">Payment due day</span>
                    <input
                      aria-label={`Payment due day ${index + 1}`}
                      className={fieldClassName}
                      type="number"
                      min={1}
                      max={31}
                      value={
                        typeof creditCard.payment_due_day === 'number'
                          ? creditCard.payment_due_day
                          : ''
                      }
                      disabled={disabled}
                      onChange={(event) =>
                        updateCreditCard({
                          payment_due_day:
                            event.target.value === '' ? undefined : Number(event.target.value),
                        })
                      }
                    />
                  </label>
                </div>
              ) : null}

              <label className="mt-3 block space-y-1.5">
                <span className="text-[11px] font-medium text-zinc-500">
                  {subtype === 'loan' || subtype === 'line_of_credit'
                    ? 'Loan or credit details'
                    : 'Notes'}
                </span>
                <textarea
                  aria-label={`Account notes ${index + 1}`}
                  className={textAreaClassName}
                  placeholder={
                    subtype === 'loan' || subtype === 'line_of_credit'
                      ? 'Interest rate, repayment date, or anything Vestry should remember.'
                      : 'Optional account context.'
                  }
                  value={typeof account.notes === 'string' ? account.notes : ''}
                  disabled={disabled}
                  onChange={(event) => updateAccount(index, { notes: event.target.value })}
                />
              </label>
            </div>
          )
        })}
      </div>
      <button
        type="button"
        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 text-[12px] font-medium text-zinc-600 transition-colors hover:border-zinc-300 hover:text-zinc-900 disabled:pointer-events-none disabled:opacity-50"
        disabled={disabled}
        onClick={() =>
          onChange({
            ...draft,
            accounts: [
              ...accounts,
              {
                draft_id: crypto.randomUUID(),
                name: 'New account',
                account_type: 'asset',
                subtype: 'checking',
                currency_code:
                  typeof draft.reporting_currency === 'string' ? draft.reporting_currency : 'HKD',
                opening_balance: 0,
                include_net_worth: true,
              },
            ],
          })
        }
      >
        <HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} aria-hidden />
        Add account
      </button>
    </div>
  )
}

function CategoriesDraftEditor({
  draft,
  onChange,
  disabled,
}: Pick<OnboardingDraftCardProps, 'draft' | 'onChange' | 'disabled'>) {
  const categories = recordArray(draft.categories)
  const updateCategory = (index: number, patch: OnboardingDraft) => {
    onChange({
      ...draft,
      categories: categories.map((category, categoryIndex) =>
        categoryIndex === index ? { ...category, ...patch } : category
      ),
    })
  }
  const descendantIds = (rootId: unknown) => {
    const descendants = new Set<unknown>()
    const pending = [rootId]
    while (pending.length > 0) {
      const parentId = pending.pop()
      for (const category of categories) {
        if (category.parent_draft_id === parentId && !descendants.has(category.draft_id)) {
          descendants.add(category.draft_id)
          pending.push(category.draft_id)
        }
      }
    }
    return descendants
  }
  const updateCategoryType = (index: number, categoryType: string) => {
    const changedId = categories[index]?.draft_id
    const affectedIds = descendantIds(changedId)
    affectedIds.add(changedId)
    onChange({
      ...draft,
      categories: categories.map((category, categoryIndex) =>
        affectedIds.has(category.draft_id)
          ? {
              ...category,
              category_type: categoryType,
              ...(categoryIndex === index ? { parent_draft_id: undefined } : {}),
            }
          : category
      ),
    })
  }
  const removeCategory = (index: number) => {
    const removedId = categories[index]?.draft_id
    onChange({
      ...draft,
      categories: categories
        .filter((_, categoryIndex) => categoryIndex !== index)
        .map((category) =>
          category.parent_draft_id === removedId
            ? { ...category, parent_draft_id: undefined }
            : category
        ),
    })
  }

  return (
    <div className="space-y-3">
      {categories.map((category, index) => (
        <div
          key={String(category.draft_id ?? index)}
          className="rounded-xl border border-zinc-200/80 bg-zinc-50/60 p-3"
        >
          <div className="mb-2 flex items-center justify-between gap-3">
            <span className="text-[11px] font-medium text-zinc-400">Category {index + 1}</span>
            <button
              type="button"
              className="inline-flex size-7 items-center justify-center rounded-md text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700 disabled:pointer-events-none disabled:opacity-40"
              aria-label={`Delete category ${index + 1}`}
              disabled={disabled}
              onClick={() => removeCategory(index)}
            >
              <HugeiconsIcon icon={Delete02Icon} size={13} strokeWidth={1.7} aria-hidden />
            </button>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="space-y-1.5 sm:col-span-2">
              <span className="text-[11px] font-medium text-zinc-500">Name</span>
              <input
                aria-label={`Category name ${index + 1}`}
                className={fieldClassName}
                value={typeof category.name === 'string' ? category.name : ''}
                disabled={disabled}
                onChange={(event) => updateCategory(index, { name: event.target.value })}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[11px] font-medium text-zinc-500">Flow</span>
              <select
                aria-label={`Category type ${index + 1}`}
                className={fieldClassName}
                value={category.category_type === 'income' ? 'income' : 'expense'}
                disabled={disabled}
                onChange={(event) => updateCategoryType(index, event.target.value)}
              >
                <option value="expense">Expense</option>
                <option value="income">Income</option>
              </select>
            </label>
            <label className="space-y-1.5">
              <span className="text-[11px] font-medium text-zinc-500">Parent</span>
              <select
                aria-label={`Parent category ${index + 1}`}
                className={fieldClassName}
                value={typeof category.parent_draft_id === 'string' ? category.parent_draft_id : ''}
                disabled={disabled}
                onChange={(event) =>
                  updateCategory(index, {
                    parent_draft_id: event.target.value || undefined,
                  })
                }
              >
                <option value="">None</option>
                {categories.map((candidate, candidateIndex) => {
                  const blockedParentIds = descendantIds(category.draft_id)
                  const isCompatible = candidate.category_type === category.category_type
                  return candidateIndex !== index &&
                    typeof candidate.draft_id === 'string' &&
                    isCompatible &&
                    !blockedParentIds.has(candidate.draft_id) ? (
                    <option key={candidate.draft_id} value={candidate.draft_id}>
                      {typeof candidate.name === 'string' ? candidate.name : 'Untitled'}
                    </option>
                  ) : null
                })}
              </select>
            </label>
          </div>
        </div>
      ))}
      <button
        type="button"
        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 text-[12px] font-medium text-zinc-600 transition-colors hover:border-zinc-300 hover:text-zinc-900 disabled:pointer-events-none disabled:opacity-50"
        disabled={disabled}
        onClick={() =>
          onChange({
            ...draft,
            categories: [
              ...categories,
              {
                draft_id: crypto.randomUUID(),
                name: 'New category',
                category_type: 'expense',
              },
            ],
          })
        }
      >
        <HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} aria-hidden />
        Add category
      </button>
    </div>
  )
}

function BudgetDraftEditor({
  draft,
  onChange,
  disabled,
  categoryOptions = [],
}: Pick<OnboardingDraftCardProps, 'draft' | 'onChange' | 'disabled' | 'categoryOptions'>) {
  const allocations = recordArray(draft.allocations)
  const tagAllocations = recordArray(draft.tag_allocations)
  const updateAllocation = (index: number, patch: OnboardingDraft) => {
    onChange({
      ...draft,
      allocations: allocations.map((allocation, allocationIndex) =>
        allocationIndex === index ? { ...allocation, ...patch } : allocation
      ),
    })
  }
  const updateTagAllocation = (index: number, patch: OnboardingDraft) => {
    onChange({
      ...draft,
      tag_allocations: tagAllocations.map((allocation, allocationIndex) =>
        allocationIndex === index ? { ...allocation, ...patch } : allocation
      ),
    })
  }

  const numberField = (key: string, label: string, value: unknown, ariaLabel = label) => (
    <label className="space-y-1.5">
      <span className="text-[11px] font-medium text-zinc-500">{label}</span>
      <input
        aria-label={ariaLabel}
        className={fieldClassName}
        type="number"
        inputMode="decimal"
        value={typeof value === 'number' ? value : ''}
        disabled={disabled}
        onChange={(event) => onChange({ ...draft, [key]: Number(event.target.value) })}
      />
    </label>
  )

  return (
    <div className="space-y-5">
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-[11px] font-medium text-zinc-500">Starting month</span>
          <input
            aria-label="Budget month"
            className={fieldClassName}
            type="month"
            value={typeof draft.month === 'string' ? draft.month : ''}
            disabled={disabled}
            onChange={(event) => onChange({ ...draft, month: event.target.value })}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-[11px] font-medium text-zinc-500">Currency</span>
          <input
            aria-label="Budget currency"
            className={fieldClassName}
            value={typeof draft.currency === 'string' ? draft.currency : ''}
            disabled={disabled}
            onChange={(event) => onChange({ ...draft, currency: event.target.value.toUpperCase() })}
          />
        </label>
        {numberField('net_monthly_income', 'Net monthly income', draft.net_monthly_income)}
        {numberField(
          'fixed_monthly_expenses',
          'Fixed monthly expenses',
          draft.fixed_monthly_expenses
        )}
        {numberField('savings_target_amount', 'Savings target', draft.savings_target_amount)}
        {numberField('total_amount', 'Total monthly budget', draft.total_amount)}
      </div>

      <div className="space-y-3 border-t border-zinc-100 pt-4">
        <h3 className="text-[12px] font-semibold text-zinc-700">Category allocations</h3>
        {allocations.map((allocation, index) => (
          <div
            key={`${String(allocation.category_id ?? 'allocation')}-${index}`}
            className="grid grid-cols-[minmax(0,1fr)_minmax(0,0.7fr)] gap-2"
          >
            <select
              aria-label={`Allocation category ${index + 1}`}
              className={fieldClassName}
              value={typeof allocation.category_id === 'string' ? allocation.category_id : ''}
              disabled={disabled}
              onChange={(event) => updateAllocation(index, { category_id: event.target.value })}
            >
              {!categoryOptions.some((option) => option.id === allocation.category_id) ? (
                <option value={String(allocation.category_id ?? '')}>
                  {String(allocation.category_id ?? 'Choose category')}
                </option>
              ) : null}
              {categoryOptions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </select>
            <input
              aria-label={`Allocation amount ${index + 1}`}
              className={fieldClassName}
              type="number"
              inputMode="decimal"
              value={typeof allocation.amount === 'number' ? allocation.amount : ''}
              disabled={disabled}
              onChange={(event) => updateAllocation(index, { amount: Number(event.target.value) })}
            />
          </div>
        ))}
      </div>

      {tagAllocations.length > 0 ? (
        <div className="space-y-3 border-t border-zinc-100 pt-4">
          <h3 className="text-[12px] font-semibold text-zinc-700">Budget guardrails</h3>
          {tagAllocations.map((allocation, index) => (
            <div
              key={`${String(allocation.tag ?? 'tag')}-${index}`}
              className="grid grid-cols-[minmax(0,1fr)_minmax(0,0.7fr)] gap-2"
            >
              <div
                aria-label={`Budget tag ${index + 1}`}
                className="flex h-9 items-center rounded-lg border border-zinc-200 bg-zinc-50 px-3 text-[12px] text-zinc-600"
              >
                {typeof allocation.tag === 'string' ? allocation.tag : 'Budget guardrail'}
              </div>
              <input
                aria-label={`Budget tag amount ${index + 1}`}
                className={fieldClassName}
                type="number"
                inputMode="decimal"
                value={typeof allocation.amount === 'number' ? allocation.amount : ''}
                disabled={disabled}
                onChange={(event) =>
                  updateTagAllocation(index, { amount: Number(event.target.value) })
                }
              />
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}

const STEP_TITLES: Record<OnboardingStep, string> = {
  profile_goals: 'How Vestry should work with you',
  accounts: 'Accounts and opening balances',
  categories: 'Category preferences',
  budget: 'Monthly budget',
}

export function OnboardingDraftCard({
  step,
  draft,
  onChange,
  disabled = false,
  className,
  categoryOptions,
}: OnboardingDraftCardProps) {
  return (
    <section
      className={cn(
        'rounded-2xl border border-zinc-200/80 bg-white p-4 shadow-[0_16px_48px_-36px_rgba(24,24,27,0.32)]',
        className
      )}
      aria-label="Current onboarding draft"
    >
      <div className="mb-4 border-b border-zinc-100 pb-3">
        <p className="text-[10px] font-medium tracking-[0.08em] text-zinc-400">Current draft</p>
        <h2 className="mt-1 text-[15px] font-semibold tracking-[-0.02em] text-zinc-900">
          {STEP_TITLES[step]}
        </h2>
      </div>
      {step === 'profile_goals' ? (
        <ProfileGoalsDraftEditor draft={draft} onChange={onChange} disabled={disabled} />
      ) : step === 'accounts' ? (
        <AccountsDraftEditor draft={draft} onChange={onChange} disabled={disabled} />
      ) : step === 'categories' ? (
        <CategoriesDraftEditor draft={draft} onChange={onChange} disabled={disabled} />
      ) : step === 'budget' ? (
        <BudgetDraftEditor
          draft={draft}
          onChange={onChange}
          disabled={disabled}
          categoryOptions={categoryOptions}
        />
      ) : (
        <p className="text-[13px] leading-6 text-zinc-500">
          Keep chatting and Vestry will shape this draft with you.
        </p>
      )}
    </section>
  )
}
