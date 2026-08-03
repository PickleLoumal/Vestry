import { VestryLogo } from '@/components/brand/VestryLogo'
import { CategoryTreeBranch } from '@/components/common/CategoryTreeBranch'
import { CurrencyFlag } from '@/components/common/CurrencyFlag'
import { MoneyParts } from '@/components/common/MoneyParts'
import { LockIcon, MinusSignIcon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { animate, motion, useMotionValue, useReducedMotion } from 'framer-motion'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { onboardingCopy } from './localization'
import type { OnboardingDraft, OnboardingLocale, OnboardingState, OnboardingStep } from './types'

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}

const textValue = (value: unknown) =>
  typeof value === 'string' || typeof value === 'number' ? String(value) : ''

const humanizePreferenceValue = (value: unknown) =>
  textValue(value)
    .replace(/[_-]+/g, ' ')
    .replace(/\b[a-z]/g, (character) => character.toUpperCase())

const LOCALIZED_PREFERENCE_VALUES: Partial<Record<OnboardingLocale, Record<string, string>>> = {
  'zh-Hans': {
    stable: '稳定',
    somewhat_variable: '有些波动',
    highly_variable: '波动较大',
    under_25: '25 岁以下',
    '25_34': '25–34 岁',
    '35_44': '35–44 岁',
    '45_54': '45–54 岁',
    '55_64': '55–64 岁',
    '65_plus': '65 岁或以上',
    employed: '受雇',
    self_employed: '自雇',
    freelance_contract: '自由职业／合约',
    student: '学生',
    not_working: '未就业',
    retired: '已退休',
    conservative: '稳健',
    balanced: '平衡',
    growth: '成长',
    dependent_children: '未成年子女',
    adult_dependents: '成年受养人',
    recurring_family_support: '定期家庭支援',
    pets: '宠物',
    no_direct_cost: '无直接住房成本',
    rent: '租住',
    own_with_mortgage: '按揭自住',
    own_outright: '无按揭自住',
    other_shared: '其他／合住',
    investment_portfolio: '投资组合',
    income_property: '收租物业',
    business_ownership: '企业权益',
    retirement_pension: '退休金／养老金',
    visa: 'Visa',
    mastercard: 'Mastercard',
    unionpay: 'UnionPay',
    generic: '其他',
    weekly: '每周',
    monthly: '每月',
    quarterly: '每季',
    yearly: '每年',
    single: '单层',
    multi: '多层',
    expense: '支出',
    income: '收入',
  },
  'zh-Hant': {
    stable: '穩定',
    somewhat_variable: '有些波動',
    highly_variable: '波動較大',
    under_25: '25 歲以下',
    '25_34': '25–34 歲',
    '35_44': '35–44 歲',
    '45_54': '45–54 歲',
    '55_64': '55–64 歲',
    '65_plus': '65 歲或以上',
    employed: '受僱',
    self_employed: '自僱',
    freelance_contract: '自由職業／合約',
    student: '學生',
    not_working: '未就業',
    retired: '已退休',
    conservative: '穩健',
    balanced: '平衡',
    growth: '成長',
    dependent_children: '未成年子女',
    adult_dependents: '成年受養人',
    recurring_family_support: '定期家庭支援',
    pets: '寵物',
    no_direct_cost: '無直接住房成本',
    rent: '租住',
    own_with_mortgage: '按揭自住',
    own_outright: '無按揭自住',
    other_shared: '其他／合住',
    investment_portfolio: '投資組合',
    income_property: '收租物業',
    business_ownership: '企業權益',
    retirement_pension: '退休金／養老金',
    visa: 'Visa',
    mastercard: 'Mastercard',
    unionpay: 'UnionPay',
    generic: '其他',
    weekly: '每週',
    monthly: '每月',
    quarterly: '每季',
    yearly: '每年',
    single: '單層',
    multi: '多層',
    expense: '支出',
    income: '收入',
  },
}

const localizedPreferenceValue = (value: unknown, locale: OnboardingLocale) => {
  const canonicalValue = textValue(value)
  return LOCALIZED_PREFERENCE_VALUES[locale]?.[canonicalValue] ?? humanizePreferenceValue(value)
}

const localizedEmptyValue = (locale: OnboardingLocale) =>
  locale === 'zh-Hans' ? '无' : locale === 'zh-Hant' ? '無' : 'None'

const localizedListValue = (value: unknown, locale: OnboardingLocale) =>
  Array.isArray(value)
    ? value
        .map((item) => localizedPreferenceValue(item, locale))
        .join(locale === 'zh-Hans' || locale === 'zh-Hant' ? '、' : ', ') ||
      localizedEmptyValue(locale)
    : ''

const FIELD_FOCUS_SETTLE_MS = 480
const FIELD_FADE_MS = 90
const FIELD_TYPE_CHARACTER_MS = 64
const FIELD_HOLD_MS = 260
const PROFILE_FIELD_FOCUS_SCALE = 1.7
const PROFILE_ENTRANCE_LOGO_SCALE = 1.65
const PROFILE_ENTRANCE_LOGO_HOLD_MS = 1400
const PROFILE_ENTRANCE_TRAVEL_SECONDS = 2.4
const PROFILE_ENTRANCE_MEASURE_MAX_FRAMES = 30
const PROFILE_FOCUS_MEASURE_MAX_FRAMES = 12
const PROFILE_CANVAS_MIN_SCALE = 0.6
const PROFILE_CANVAS_MAX_SCALE = 2
const PROFILE_CANVAS_ZOOM_STEP = 0.2

type ProfileEntranceStage = 'idle' | 'positioning' | 'logo' | 'form'

export type ProfileCanvasDragConstraints = {
  left: number
  right: number
  top: number
  bottom: number
}

export function calculateProfileCanvasDragConstraints({
  viewportWidth,
  viewportHeight = viewportWidth * 0.68,
  formWidth,
  formHeight = viewportHeight,
  scale,
  occludedRightWidth,
}: {
  viewportWidth: number
  viewportHeight?: number
  formWidth: number
  formHeight?: number
  scale: number
  occludedRightWidth: number
}): ProfileCanvasDragConstraints {
  const safeViewportWidth = Math.max(640, viewportWidth)
  const safeViewportHeight = Math.max(480, viewportHeight)
  const visibleWidth = Math.max(320, safeViewportWidth - Math.max(0, occludedRightWidth))
  const scaledFormWidth = Math.max(formWidth, 640) * Math.max(0.01, scale)
  const scaledFormHeight = Math.max(formHeight, 480) * Math.max(0.01, scale)
  const horizontalOverflow = Math.max(0, scaledFormWidth - visibleWidth)
  const verticalOverflow = Math.max(0, scaledFormHeight - safeViewportHeight)
  const verticalTravel = Math.ceil(Math.max(420, verticalOverflow / 2 + safeViewportHeight * 0.35))

  return {
    left: -Math.ceil(Math.max(420, horizontalOverflow + visibleWidth * 0.1)),
    right: Math.ceil(Math.max(420, occludedRightWidth * 0.8, safeViewportWidth * 0.22)),
    top: -verticalTravel,
    bottom: verticalTravel,
  }
}

export function calculateProfileCanvasFocusTranslation({
  viewportCenter,
  formCenter,
  fieldCenter,
  currentTranslation,
  currentScale,
  targetScale,
  minTranslation,
  maxTranslation,
}: {
  viewportCenter: number
  formCenter: number
  fieldCenter: number
  currentTranslation: number
  currentScale: number
  targetScale: number
  minTranslation: number
  maxTranslation: number
}): number {
  const fieldOffsetFromFormCenter = (fieldCenter - formCenter) / Math.max(0.01, currentScale)
  const unshiftedFormCenter = formCenter - currentTranslation
  const translation = viewportCenter - unshiftedFormCenter - fieldOffsetFromFormCenter * targetScale
  return Math.min(maxTranslation, Math.max(minTranslation, translation))
}

export function calculateProfileCanvasLogoTranslation({
  viewportCenter,
  formCenter,
  logoCenter,
  targetScale,
}: {
  viewportCenter: number
  formCenter: number
  logoCenter: number
  targetScale: number
}): number {
  const logoOffsetFromFormCenter = logoCenter - formCenter
  return viewportCenter - formCenter - logoOffsetFromFormCenter * targetScale
}

const ProfileAnimationContext = createContext<{
  animateUpdates: boolean
  onFieldAnimationComplete: (fieldKey: string) => void
}>({
  animateUpdates: false,
  onFieldAnimationComplete: () => undefined,
})

const asRecords = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.map(asRecord) : []

function stageDraft(state: OnboardingState, step: OnboardingStep): Record<string, unknown> {
  return asRecord(
    state.steps.find((candidate) => candidate.step === step)?.draft as OnboardingDraft
  )
}

function onboardingFieldValues(state: OnboardingState): Record<string, string> {
  const locale = state.locale ?? 'en'
  const baseline = stageDraft(state, 'baseline')
  const profile = stageDraft(state, 'profile')
  const accounts = stageDraft(state, 'accounts')
  const categories = stageDraft(state, 'categories')
  const budget = stageDraft(state, 'budget')
  const tagPercentages = asRecord(baseline.expense_tag_percentages)
  const cashAccounts = asRecords(accounts.cash_accounts)
  const creditCards = asRecords(accounts.credit_cards)
  const installments = asRecords(accounts.installments)
  const subscriptions = asRecords(accounts.subscriptions)
  const categoryRows = asRecords(categories.categories)
  const categoryAllocations = asRecords(budget.category_allocations)
  const values: Record<string, string> = {
    'baseline.preferred_name': textValue(baseline.preferred_name),
    'baseline.reporting_currency': textValue(baseline.reporting_currency),
    'baseline.average_monthly_take_home_income': textValue(
      baseline.average_monthly_take_home_income
    ),
    'baseline.average_monthly_all_in_expenses': textValue(baseline.average_monthly_all_in_expenses),
    'baseline.income_stability': localizedPreferenceValue(baseline.income_stability, locale),
    'baseline.fixed_percentage': textValue(tagPercentages['Fixed Expenses']),
    'baseline.daily_percentage': textValue(tagPercentages['Daily Expenses']),
    'baseline.unexpected_percentage': textValue(tagPercentages['Unexpected Expenses']),
    'profile.age_band': localizedPreferenceValue(profile.age_band, locale),
    'profile.employment_status': localizedPreferenceValue(profile.employment_status, locale),
    'profile.risk_posture': localizedPreferenceValue(profile.risk_posture, locale),
    'profile.primary_financial_goal': textValue(profile.primary_financial_goal),
    'profile.household_responsibilities': localizedListValue(
      profile.household_responsibilities,
      locale
    ),
    'profile.off_ledger_assets': localizedListValue(profile.off_ledger_assets, locale),
    'profile.housing_status': localizedPreferenceValue(profile.housing_status, locale),
    'accounts.cash_count': textValue(cashAccounts.length || ''),
    'accounts.card_count': textValue(creditCards.length || ''),
    'accounts.installment_count': textValue(installments.length || ''),
    'accounts.subscription_count': textValue(subscriptions.length || ''),
    'categories.hierarchy_mode': localizedPreferenceValue(categories.hierarchy_mode, locale),
    'categories.count': textValue(categoryRows.length || ''),
    'budget.month': textValue(budget.month),
    'budget.currency': textValue(budget.currency),
    'budget.planned_monthly_savings': textValue(budget.planned_monthly_savings),
    'budget.ordinary_expense_budget': textValue(budget.ordinary_expense_budget),
    'budget.category_allocation_count': textValue(categoryAllocations.length || ''),
  }

  cashAccounts.forEach((account, index) => {
    values[`accounts.cash.${index}.name`] = textValue(account.name)
    values[`accounts.cash.${index}.balance`] = textValue(account.balance)
    values[`accounts.cash.${index}.currency_code`] = textValue(account.currency_code)
  })
  creditCards.forEach((card, index) => {
    values[`accounts.cards.${index}.name`] = textValue(card.name)
    values[`accounts.cards.${index}.network`] = localizedPreferenceValue(card.card_network, locale)
    values[`accounts.cards.${index}.last4`] = textValue(card.card_last4)
    values[`accounts.cards.${index}.exposure`] = textValue(card.bank_total_exposure)
    values[`accounts.cards.${index}.limit`] = textValue(card.credit_limit)
  })
  installments.forEach((installment, index) => {
    values[`accounts.installments.${index}.name`] = textValue(installment.name)
    values[`accounts.installments.${index}.total`] = textValue(installment.amount)
    values[`accounts.installments.${index}.progress`] = `${textValue(
      installment.installments_paid
    )}/${textValue(installment.installments_total)}`
  })
  subscriptions.forEach((subscription, index) => {
    values[`accounts.subscriptions.${index}.name`] = textValue(subscription.name)
    values[`accounts.subscriptions.${index}.amount`] = textValue(subscription.amount)
    values[`accounts.subscriptions.${index}.currency`] = textValue(subscription.currency)
    values[`accounts.subscriptions.${index}.schedule`] = localizedPreferenceValue(
      subscription.schedule?.frequency,
      locale
    )
    values[`accounts.subscriptions.${index}.schedule_effective_from`] = textValue(
      subscription.schedule?.effective_from
    )
    values[`accounts.subscriptions.${index}.account`] = textValue(subscription.account_draft_id)
  })
  categoryRows.forEach((category, index) => {
    values[`categories.item.${index}`] = textValue(category.name)
  })

  return values
}

function changedProfileFields(
  previousValues: Record<string, string>,
  nextValues: Record<string, string>
): string[] {
  return Object.keys(nextValues).filter(
    (fieldKey) => previousValues[fieldKey] !== nextValues[fieldKey]
  )
}

function profileFieldElement(scroller: HTMLElement, fieldKey: string | null): HTMLElement | null {
  if (!fieldKey) return null
  return (
    Array.from(scroller.querySelectorAll<HTMLElement>('[data-profile-field]')).find(
      (candidate) => candidate.dataset.profileField === fieldKey
    ) ?? null
  )
}

function scrollToProfileAnchor(scroller: HTMLElement, target: HTMLElement) {
  const scrollerRect = scroller.getBoundingClientRect()
  const targetRect = target.getBoundingClientRect()
  const measuredTop = targetRect.top - scrollerRect.top + scroller.scrollTop
  const relativeTop = measuredTop || target.offsetTop
  const viewportHeight = scroller.clientHeight || scrollerRect.height
  const unclampedTargetTop = Math.max(0, relativeTop - (viewportHeight - targetRect.height) / 2)
  const maxScrollTop = scroller.scrollHeight
    ? Math.max(0, scroller.scrollHeight - viewportHeight)
    : Number.POSITIVE_INFINITY
  const targetTop = Math.min(maxScrollTop, unclampedTargetTop)
  if (typeof scroller.scrollTo === 'function') {
    scroller.scrollTo({ top: targetTop, behavior: 'smooth' })
    return targetTop
  }
  scroller.scrollTop = targetTop
  return targetTop
}

function useAnimatedText(value: unknown, current: boolean, fieldKey: string) {
  const target = textValue(value)
  const { animateUpdates, onFieldAnimationComplete } = useContext(ProfileAnimationContext)
  const [shown, setShown] = useState(() => (animateUpdates ? '' : target))
  const [fading, setFading] = useState(false)
  const previousTargetRef = useRef(animateUpdates ? '' : target)

  useEffect(() => {
    if (!current) return
    if (target === previousTargetRef.current) {
      const completeTimer = window.setTimeout(
        () => onFieldAnimationComplete(fieldKey),
        FIELD_HOLD_MS
      )
      return () => window.clearTimeout(completeTimer)
    }
    previousTargetRef.current = target
    let typeTimer: number | undefined
    let fadeTimer: number | undefined
    let completeTimer: number | undefined
    const focusTimer = window.setTimeout(() => {
      setFading(true)
      fadeTimer = window.setTimeout(() => {
        setShown('')
        setFading(false)
        const characters = [...target]
        if (!characters.length) {
          completeTimer = window.setTimeout(() => onFieldAnimationComplete(fieldKey), FIELD_HOLD_MS)
          return
        }
        let index = 0
        typeTimer = window.setInterval(() => {
          index += 1
          setShown(characters.slice(0, index).join(''))
          if (index >= characters.length && typeTimer !== undefined) {
            window.clearInterval(typeTimer)
            completeTimer = window.setTimeout(
              () => onFieldAnimationComplete(fieldKey),
              FIELD_HOLD_MS
            )
          }
        }, FIELD_TYPE_CHARACTER_MS)
      }, FIELD_FADE_MS)
    }, FIELD_FOCUS_SETTLE_MS)
    return () => {
      window.clearTimeout(focusTimer)
      if (fadeTimer !== undefined) window.clearTimeout(fadeTimer)
      if (typeTimer !== undefined) window.clearInterval(typeTimer)
      if (completeTimer !== undefined) window.clearTimeout(completeTimer)
    }
  }, [current, fieldKey, onFieldAnimationComplete, target])

  return { fading, shown }
}

function AnimatedValue({
  value,
  empty,
  label,
  current,
  id,
  fieldKey,
}: {
  value: unknown
  empty: string
  label: string
  current: boolean
  id: string
  fieldKey: string
}) {
  const { fading, shown } = useAnimatedText(value, current, fieldKey)

  return (
    <input
      id={id}
      aria-label={label}
      readOnly
      value={shown || empty}
      data-current={current || undefined}
      className={`min-h-9 w-full min-w-0 cursor-default border-0 bg-transparent px-0 text-[13px] font-medium leading-5 outline-none transition-opacity duration-300 ${shown ? 'text-zinc-900' : 'text-zinc-300'} ${fading ? 'opacity-0' : 'opacity-100'}`}
    />
  )
}

function Field({
  label,
  value,
  empty = '',
  order,
  fieldKey,
  current,
}: {
  label: string
  value: unknown
  empty?: string
  order: number
  fieldKey: string
  current: boolean
}) {
  const inputId = `onboarding-profile-${fieldKey.replaceAll('.', '-')}`
  return (
    <div
      className="min-w-0"
      data-animation-order={order}
      data-profile-field={fieldKey}
      data-current={current || undefined}
    >
      <label className="block" htmlFor={inputId}>
        <span
          data-current={current || undefined}
          className="mb-1.5 block text-[11px] font-medium leading-4 text-zinc-500 transition-colors duration-300 data-[current=true]:text-zinc-950"
        >
          {label}
        </span>
        <AnimatedValue
          value={value}
          empty={empty}
          label={label}
          current={current}
          id={inputId}
          fieldKey={fieldKey}
        />
      </label>
    </div>
  )
}

type CategoryTreeNode = {
  id: string
  name: unknown
  categoryType: string
  parentId: string
  sourceIndex: number
  children: CategoryTreeNode[]
}

function buildCategoryTree(rows: Record<string, unknown>[]): CategoryTreeNode[] {
  const nodes = rows.map((row, sourceIndex) => ({
    id: textValue(row.draft_id) || `category-${sourceIndex}`,
    name: row.name,
    categoryType: textValue(row.category_type).toLowerCase(),
    parentId: textValue(row.parent_draft_id),
    sourceIndex,
    children: [],
  }))
  const nodesById = new Map(nodes.map((node) => [node.id, node]))
  const roots: CategoryTreeNode[] = []

  for (const node of nodes) {
    const parent = node.parentId ? nodesById.get(node.parentId) : undefined
    if (parent && parent.categoryType === node.categoryType) {
      parent.children.push(node)
    } else {
      roots.push(node)
    }
  }

  return roots
}

function CategoryTreeValue({
  node,
  depth,
  activeFieldKey,
}: {
  node: CategoryTreeNode
  depth: number
  activeFieldKey: string | null
}) {
  const fieldKey = `categories.item.${node.sourceIndex}`
  const current = activeFieldKey === fieldKey
  const { fading, shown } = useAnimatedText(node.name, current, fieldKey)
  const label = textValue(node.name)

  return (
    <output
      aria-label={label}
      data-animation-order={62 + node.sourceIndex}
      data-profile-field={fieldKey}
      data-current={current || undefined}
      className={`block min-w-0 transition-all duration-300 ${depth === 0 ? 'text-[13px] font-medium leading-5' : 'text-[12px] leading-5'} ${shown ? 'text-zinc-900' : 'text-zinc-300'} ${current ? 'translate-x-0.5 text-zinc-950' : ''} ${fading ? 'opacity-0' : 'opacity-100'}`}
    >
      {shown}
    </output>
  )
}

function CategoryTree({
  rows,
  activeFieldKey,
  locale,
}: {
  rows: Record<string, unknown>[]
  activeFieldKey: string | null
  locale: OnboardingLocale
}) {
  const roots = buildCategoryTree(rows)

  return (
    <div className="mt-6 space-y-8" data-category-tree>
      {(['expense', 'income'] as const).map((categoryType) => {
        const groupRoots = roots.filter((node) => node.categoryType === categoryType)
        if (!groupRoots.length) return null

        const headingId = `onboarding-categories-${categoryType}-heading`
        return (
          <section
            key={categoryType}
            data-category-group={categoryType}
            aria-labelledby={headingId}
          >
            <h4 id={headingId} className="mb-4 text-[11px] font-medium leading-4 text-zinc-500">
              {localizedPreferenceValue(categoryType, locale)}
            </h4>
            <div
              role="tree"
              aria-labelledby={headingId}
              className="grid grid-cols-4 gap-x-8 gap-y-6"
            >
              {groupRoots.map((node) => (
                <CategoryTreeBranch
                  key={node.id}
                  node={node}
                  getNodeId={(branchNode) => branchNode.id}
                  getChildren={(branchNode) => branchNode.children}
                  renderNode={(branchNode, depth) => (
                    <CategoryTreeValue
                      node={branchNode}
                      depth={depth}
                      activeFieldKey={activeFieldKey}
                    />
                  )}
                />
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}

function CurrencyField({
  label,
  value,
  order,
  fieldKey,
  current,
}: {
  label: string
  value: unknown
  order: number
  fieldKey: string
  current: boolean
}) {
  const inputId = `onboarding-profile-${fieldKey.replaceAll('.', '-')}`
  const { fading, shown } = useAnimatedText(value, current, fieldKey)
  const showFlag = /^[A-Z]{3}$/.test(shown.trim().toUpperCase())

  return (
    <div
      className="min-w-0"
      data-animation-order={order}
      data-profile-field={fieldKey}
      data-current={current || undefined}
    >
      <label className="block" htmlFor={inputId}>
        <span
          data-current={current || undefined}
          className="mb-1.5 block text-[11px] font-medium leading-4 text-zinc-500 transition-colors duration-300 data-[current=true]:text-zinc-950"
        >
          {label}
        </span>
        <span
          className={`flex min-h-9 items-center gap-1.5 transition-opacity duration-300 ${fading ? 'opacity-0' : 'opacity-100'}`}
        >
          {showFlag ? <CurrencyFlag code={shown} variant="small" /> : null}
          <input
            id={inputId}
            aria-label={label}
            readOnly
            value={shown}
            data-current={current || undefined}
            className={`min-h-9 min-w-0 flex-1 cursor-default border-0 bg-transparent px-0 text-[13px] font-medium leading-5 outline-none ${shown ? 'text-zinc-900' : 'text-zinc-300'}`}
          />
        </span>
      </label>
    </div>
  )
}

const ONBOARDING_MONEY_OPTIONS = { maximumFractionDigits: 2 } as const

function AnimatedMoneyValue({
  value,
  currency,
  empty,
  label,
  current,
  id,
  fieldKey,
}: {
  value: unknown
  currency: unknown
  empty: string
  label: string
  current: boolean
  id: string
  fieldKey: string
}) {
  const { fading, shown } = useAnimatedText(value, current, fieldKey)
  const amount = Number(shown)
  const hasAmount = shown !== '' && Number.isFinite(amount)

  return (
    <output
      id={id}
      aria-label={label}
      data-current={current || undefined}
      className={`block min-h-9 w-full min-w-0 text-[13px] font-medium leading-9 outline-none transition-opacity duration-300 ${shown ? 'text-zinc-900' : 'text-zinc-300'} ${fading ? 'opacity-0' : 'opacity-100'}`}
    >
      {hasAmount ? (
        <MoneyParts
          amount={amount}
          currency={textValue(currency)}
          options={ONBOARDING_MONEY_OPTIONS}
        />
      ) : (
        empty
      )}
    </output>
  )
}

function MoneyField({
  label,
  value,
  currency,
  empty = '',
  order,
  fieldKey,
  currencyFieldKey,
  currencyOrder,
  activeFieldKey,
}: {
  label: string
  value: unknown
  currency: unknown
  empty?: string
  order: number
  fieldKey: string
  currencyFieldKey?: string
  currencyOrder?: number
  activeFieldKey: string | null
}) {
  const outputId = `onboarding-profile-${fieldKey.replaceAll('.', '-')}`
  const currentFieldKey =
    activeFieldKey === currencyFieldKey
      ? currencyFieldKey
      : activeFieldKey === fieldKey
        ? fieldKey
        : null
  const current = currentFieldKey !== null

  return (
    <div
      className="relative min-w-0"
      data-animation-order={order}
      data-profile-field={fieldKey}
      data-current={current || undefined}
    >
      {currencyFieldKey ? (
        <span
          aria-hidden
          data-animation-order={currencyOrder ?? order}
          data-profile-field={currencyFieldKey}
          data-current={activeFieldKey === currencyFieldKey || undefined}
          className="pointer-events-none absolute inset-0"
        />
      ) : null}
      <span
        data-current={current || undefined}
        className="mb-1.5 block text-[11px] font-medium leading-4 text-zinc-500 transition-colors duration-300 data-[current=true]:text-zinc-950"
      >
        {label}
      </span>
      <AnimatedMoneyValue
        value={value}
        currency={currency}
        empty={empty}
        label={label}
        current={current}
        id={outputId}
        fieldKey={currentFieldKey ?? fieldKey}
      />
    </div>
  )
}

function LockedSection({
  title,
  fields,
  label,
}: { title: string; fields: string[]; label: string }) {
  return (
    <fieldset className="px-6 py-6 opacity-35 transition-opacity duration-300">
      <legend className="sr-only">{title}</legend>
      <div className="flex items-center justify-between gap-3 border-b border-zinc-100 pb-2">
        <h3 className="text-[12px] font-medium text-zinc-700">{title}</h3>
        <span className="inline-flex items-center gap-1 text-[10px] text-zinc-400">
          <HugeiconsIcon icon={LockIcon} size={11} strokeWidth={1.8} aria-hidden />
          {label}
        </span>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {fields.map((field) => (
          <div key={field} className="min-w-0">
            <p className="mb-1.5 text-[11px] font-medium leading-4 text-zinc-500">{field}</p>
            <div className="h-9" aria-label={field} aria-disabled="true" />
          </div>
        ))}
      </div>
    </fieldset>
  )
}

export function profileProgress(state: OnboardingState): number {
  const complete = state.steps.filter(
    (step) => step.status === 'reviewed' || step.status === 'confirmed'
  ).length
  const currentHasDraft = state.steps.some(
    (step) => step.status === 'draft' && Object.keys(asRecord(step.draft)).length > 0
  )
  return Math.round(((complete + (currentHasDraft ? 0.5 : 0)) / state.steps.length) * 100)
}

export function OnboardingProfileForm({
  state,
  locale,
  followUpdatesRequestKey = 0,
  pauseFollowRequestKey = 0,
  onFollowUpdatesChange,
  onActiveFieldChange,
  draggableCanvas = false,
  entranceActive = false,
  onEntranceReveal,
  onEntranceComplete,
}: {
  state: OnboardingState
  locale: OnboardingLocale
  followUpdatesRequestKey?: number
  pauseFollowRequestKey?: number
  onFollowUpdatesChange?: (following: boolean) => void
  onActiveFieldChange?: (fieldKey: string | null) => void
  draggableCanvas?: boolean
  entranceActive?: boolean
  onEntranceReveal?: () => void
  onEntranceComplete?: () => void
}) {
  const copy = onboardingCopy(locale)
  const baseline = stageDraft(state, 'baseline')
  const profile = stageDraft(state, 'profile')
  const accounts = stageDraft(state, 'accounts')
  const categories = stageDraft(state, 'categories')
  const budget = stageDraft(state, 'budget')
  const tagPercentages = asRecord(baseline.expense_tag_percentages)
  const cashAccounts = asRecords(accounts.cash_accounts)
  const creditCards = asRecords(accounts.credit_cards)
  const installments = asRecords(accounts.installments)
  const subscriptions = asRecords(accounts.subscriptions)
  const categoryRows = asRecords(categories.categories)
  const categoryAllocations = asRecords(budget.category_allocations)
  const reportingCurrency = textValue(baseline.reporting_currency)
  const budgetCurrency = textValue(budget.currency) || reportingCurrency
  const cardCurrencyByDraftId = new Map(
    creditCards.map((card) => [textValue(card.draft_id), textValue(card.currency_code)] as const)
  )
  const accountNameByDraftId = new Map(
    [...cashAccounts, ...creditCards].map(
      (account) => [textValue(account.draft_id), textValue(account.name)] as const
    )
  )
  const formRef = useRef<HTMLFormElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const reportedActiveFieldRef = useRef<string | null>(null)
  const hasMountedRef = useRef(false)
  const entranceCompletedRef = useRef(false)
  const entrancePositionedRef = useRef(false)
  const handledFollowUpdatesRequestKeyRef = useRef(0)
  const [followUpdates, setFollowUpdates] = useState(true)
  const [animationQueue, setAnimationQueue] = useState<string[]>([])
  const [cameraFocusRequestKey, setCameraFocusRequestKey] = useState(0)
  const [entranceStage, setEntranceStage] = useState<ProfileEntranceStage>(() =>
    entranceActive && draggableCanvas ? 'positioning' : 'idle'
  )
  const [dragConstraints, setDragConstraints] = useState<ProfileCanvasDragConstraints>(() =>
    calculateProfileCanvasDragConstraints({
      viewportWidth: 1440,
      formWidth: 1312,
      scale: 1,
      occludedRightWidth: 548,
    })
  )
  const formX = useMotionValue(0)
  const formY = useMotionValue(0)
  const formScale = useMotionValue(1)
  const shouldReduceMotion = useReducedMotion()
  const activeFieldKey = animationQueue[0] ?? state.formProgress?.currentField ?? null
  const fieldValues = useMemo(() => onboardingFieldValues(state), [state])
  const backendFieldOrder = useMemo(
    () =>
      new Map(
        (state.formProgress?.fields ?? []).map((field, index) => [field.key, index] as const)
      ),
    [state.formProgress?.fields]
  )
  const previousFieldValuesRef = useRef(fieldValues)
  const activeSection = state.currentStep ?? 'budget'
  const sectionIsCurrent = (step: OnboardingStep) =>
    activeSection === 'review' || activeSection === step
  const stageIsAvailable = (step: OnboardingStep) => {
    const stage = state.steps.find((candidate) => candidate.step === step)
    return Boolean(
      stage && (stage.status !== 'pending' || Object.keys(asRecord(stage.draft)).length)
    )
  }
  const labels =
    locale === 'zh-Hans'
      ? {
          baseline: '现金流基线',
          income: '平均每月到手收入',
          spending: '平均每月总支出',
          stability: '收入稳定性',
          fixed: '固定支出比例',
          daily: '日常支出比例',
          unexpected: '意外支出比例',
          ageBand: '年龄段',
          employment: '职业状态',
          goal: '主要财务目标',
          household: '家庭责任',
          offLedgerAssets: '账外资产',
          housing: '居住情况',
          cashAssets: '资产账户',
          cardLiabilities: '信用卡负债',
          installments: '分期',
          subscriptions: '订阅',
          cardNetwork: '卡组织',
          last4: '末四位',
          frequency: '频率',
          billingDate: '扣款日期',
          chargedAccount: '扣款账户',
          amount: '金额',
          name: '名称',
          totalRepayment: '还款总额',
          installmentProgress: '分期进度',
          balance: '精确余额',
          exposure: '总占用额',
          creditLimit: '信用额度',
          hierarchy: '分类层级',
          categoryCount: '分类数量',
          effectiveMonth: '生效月份',
          savings: '计划每月储蓄',
          ordinaryBudget: '普通支出预算',
          allocationCount: '分类预算项',
          stageStatus: '阶段状态',
          zoomOut: '缩小画布',
          zoomIn: '放大画布',
        }
      : locale === 'zh-Hant'
        ? {
            baseline: '現金流基線',
            income: '平均每月到手收入',
            spending: '平均每月總支出',
            stability: '收入穩定性',
            fixed: '固定支出比例',
            daily: '日常支出比例',
            unexpected: '意外支出比例',
            ageBand: '年齡段',
            employment: '職業狀態',
            goal: '主要財務目標',
            household: '家庭責任',
            offLedgerAssets: '帳外資產',
            housing: '居住情況',
            cashAssets: '資產帳戶',
            cardLiabilities: '信用卡負債',
            installments: '分期',
            subscriptions: '訂閱',
            cardNetwork: '卡組織',
            last4: '末四位',
            frequency: '頻率',
            billingDate: '扣款日期',
            chargedAccount: '扣款帳戶',
            amount: '金額',
            name: '名稱',
            totalRepayment: '還款總額',
            installmentProgress: '分期進度',
            balance: '精確餘額',
            exposure: '總佔用額',
            creditLimit: '信用額度',
            hierarchy: '分類層級',
            categoryCount: '分類數量',
            effectiveMonth: '生效月份',
            savings: '計劃每月儲蓄',
            ordinaryBudget: '普通支出預算',
            allocationCount: '分類預算項',
            stageStatus: '階段狀態',
            zoomOut: '縮小畫布',
            zoomIn: '放大畫布',
          }
        : {
            baseline: 'Cash flow baseline',
            income: 'Average monthly take-home income',
            spending: 'Average monthly all-in spending',
            stability: 'Income stability',
            fixed: 'Fixed expense share',
            daily: 'Daily expense share',
            unexpected: 'Unexpected expense share',
            ageBand: 'Age band',
            employment: 'Employment status',
            goal: 'Primary financial goal',
            household: 'Household responsibilities',
            offLedgerAssets: 'Off-ledger assets',
            housing: 'Housing status',
            cashAssets: 'Asset accounts',
            cardLiabilities: 'Credit card liabilities',
            installments: 'Installments',
            subscriptions: 'Subscriptions',
            cardNetwork: 'Card network',
            last4: 'Last four digits',
            frequency: 'Frequency',
            billingDate: 'Billing date',
            chargedAccount: 'Charged account',
            amount: 'Amount',
            name: 'Name',
            totalRepayment: 'Total repayment',
            installmentProgress: 'Installment progress',
            balance: 'Exact balance',
            exposure: 'Total exposure',
            creditLimit: 'Credit limit',
            hierarchy: 'Category hierarchy',
            categoryCount: 'Category count',
            effectiveMonth: 'Effective month',
            savings: 'Planned monthly savings',
            ordinaryBudget: 'Ordinary expense budget',
            allocationCount: 'Category allocations',
            stageStatus: 'Stage status',
            zoomOut: 'Zoom out canvas',
            zoomIn: 'Zoom in canvas',
          }

  const measureCanvas = useCallback(
    (targetScale = formScale.get()) => {
      const form = formRef.current
      const region = form?.closest<HTMLElement>('[data-onboarding-profile-region]')
      if (!form || !region) return null
      const formRect = form.getBoundingClientRect()
      const regionRect = region.getBoundingClientRect()
      if (!formRect.width || !regionRect.width) return null
      const overlay = region
        .closest<HTMLElement>('[data-onboarding-layout]')
        ?.querySelector<HTMLElement>('[data-testid="onboarding-chat-overlay"]')
      const overlayRect = overlay?.getBoundingClientRect()
      const visibleRight =
        overlayRect && overlayRect.left > regionRect.left && overlayRect.left < regionRect.right
          ? overlayRect.left
          : regionRect.right
      const occludedRightWidth = Math.max(0, regionRect.right - visibleRight)
      const currentScale = Math.max(0.01, formScale.get())
      const formWidth = form.scrollWidth || formRect.width / currentScale
      const constraints = calculateProfileCanvasDragConstraints({
        viewportWidth: regionRect.width,
        viewportHeight: regionRect.height,
        formWidth,
        formHeight: formRect.height / currentScale,
        scale: targetScale,
        occludedRightWidth,
      })
      setDragConstraints(constraints)
      return { constraints, formRect, regionRect, visibleRight, currentScale }
    },
    [formScale]
  )

  useLayoutEffect(() => {
    if (!entranceActive || !draggableCanvas || entranceCompletedRef.current) {
      return
    }

    if (entrancePositionedRef.current) {
      if (entranceStage === 'positioning') setEntranceStage('logo')
      return
    }

    if (shouldReduceMotion) {
      formX.jump(0)
      formY.jump(0)
      formScale.jump(1)
      setEntranceStage('idle')
      entranceCompletedRef.current = true
      onEntranceReveal?.()
      onEntranceComplete?.()
      return
    }

    let cancelled = false
    let frameId = 0
    let measuredFrames = 0

    const finishWithoutEntrance = () => {
      formX.jump(0)
      formY.jump(0)
      formScale.jump(1)
      setEntranceStage('idle')
      entranceCompletedRef.current = true
      onEntranceReveal?.()
      onEntranceComplete?.()
    }

    const positionLogo = () => {
      if (cancelled) return
      const form = formRef.current
      const logo = form?.querySelector<HTMLElement>('[data-testid="onboarding-profile-logo"]')
      const logoArtwork = logo?.querySelector<HTMLElement>('img') ?? logo
      const region = form?.closest<HTMLElement>('[data-onboarding-profile-region]')
      const formRect = form?.getBoundingClientRect()
      const logoRect = logoArtwork?.getBoundingClientRect()
      const regionRect = region?.getBoundingClientRect()
      const hasMeasurableCanvas = Boolean(
        formRect?.width &&
          formRect.height &&
          logoRect?.width &&
          logoRect.height &&
          regionRect?.width &&
          regionRect.height
      )

      if (!formRect || !logoRect || !regionRect || !hasMeasurableCanvas) {
        measuredFrames += 1
        if (measuredFrames >= PROFILE_ENTRANCE_MEASURE_MAX_FRAMES) {
          finishWithoutEntrance()
          return
        }
        frameId = window.requestAnimationFrame(positionLogo)
        return
      }

      const formCenterX = formRect.left + formRect.width / 2
      const formCenterY = formRect.top + formRect.height / 2
      const logoCenterX = logoRect.left + logoRect.width / 2
      const logoCenterY = logoRect.top + logoRect.height / 2
      const viewportCenterX = regionRect.left + regionRect.width / 2
      const viewportCenterY = regionRect.top + regionRect.height / 2

      entrancePositionedRef.current = true
      formScale.jump(PROFILE_ENTRANCE_LOGO_SCALE)
      formX.jump(
        calculateProfileCanvasLogoTranslation({
          viewportCenter: viewportCenterX,
          formCenter: formCenterX,
          logoCenter: logoCenterX,
          targetScale: PROFILE_ENTRANCE_LOGO_SCALE,
        })
      )
      formY.jump(
        calculateProfileCanvasLogoTranslation({
          viewportCenter: viewportCenterY,
          formCenter: formCenterY,
          logoCenter: logoCenterY,
          targetScale: PROFILE_ENTRANCE_LOGO_SCALE,
        })
      )
      setEntranceStage('logo')
    }

    frameId = window.requestAnimationFrame(positionLogo)
    return () => {
      cancelled = true
      window.cancelAnimationFrame(frameId)
    }
  }, [
    draggableCanvas,
    entranceActive,
    entranceStage,
    formScale,
    formX,
    formY,
    onEntranceComplete,
    onEntranceReveal,
    shouldReduceMotion,
  ])

  useEffect(() => {
    if (!entranceActive || entranceStage !== 'logo' || shouldReduceMotion) return
    const timer = window.setTimeout(() => {
      setEntranceStage('form')
      onEntranceReveal?.()
    }, PROFILE_ENTRANCE_LOGO_HOLD_MS)
    return () => window.clearTimeout(timer)
  }, [entranceActive, entranceStage, onEntranceReveal, shouldReduceMotion])

  useEffect(() => {
    if (!entranceActive || entranceStage !== 'form' || shouldReduceMotion) return
    const transition = {
      duration: PROFILE_ENTRANCE_TRAVEL_SECONDS,
      ease: [0.76, 0, 0.24, 1] as const,
    }
    const animations = [
      animate(formX, 0, transition),
      animate(formY, 0, transition),
      animate(formScale, 1, transition),
    ]
    let cancelled = false
    void Promise.all(animations).then(() => {
      if (cancelled || entranceCompletedRef.current) return
      entranceCompletedRef.current = true
      onEntranceComplete?.()
    })
    return () => {
      cancelled = true
      animations.forEach((animation) => animation.stop())
    }
  }, [
    entranceActive,
    entranceStage,
    formScale,
    formX,
    formY,
    onEntranceComplete,
    shouldReduceMotion,
  ])

  const resetProfileCamera = useCallback(() => {
    if (!draggableCanvas) return
    const transition = shouldReduceMotion
      ? { duration: 0 }
      : { type: 'spring' as const, stiffness: 230, damping: 28, mass: 0.9 }
    measureCanvas(1)
    animate(formX, 0, transition)
    animate(formY, 0, transition)
    animate(formScale, 1, transition)
  }, [draggableCanvas, formScale, formX, formY, measureCanvas, shouldReduceMotion])

  const focusProfileCamera = useCallback(
    (fieldKey: string) => {
      if (!draggableCanvas) return false
      const form = formRef.current
      const field = form ? profileFieldElement(form, fieldKey) : null
      const geometry = measureCanvas(PROFILE_FIELD_FOCUS_SCALE)
      if (!form || !field || !geometry) return false
      const scroller = scrollRef.current
      const currentScrollTop = scroller?.scrollTop ?? 0
      const targetScrollTop = scroller ? scrollToProfileAnchor(scroller, field) : currentScrollTop
      const scrollDelta = targetScrollTop - currentScrollTop
      const fieldRect = field.getBoundingClientRect()
      const formCenterX = geometry.formRect.left + geometry.formRect.width / 2
      const formCenterY = geometry.formRect.top + geometry.formRect.height / 2
      const fieldCenterX = fieldRect.left + fieldRect.width / 2
      const fieldCenterYAfterScroll =
        fieldRect.top + fieldRect.height / 2 - scrollDelta * geometry.currentScale
      const viewportCenterX = geometry.regionRect.left + geometry.regionRect.width / 2
      const viewportCenterY = geometry.regionRect.top + geometry.regionRect.height / 2
      const targetX = calculateProfileCanvasFocusTranslation({
        viewportCenter: viewportCenterX,
        formCenter: formCenterX,
        fieldCenter: fieldCenterX,
        currentTranslation: formX.get(),
        currentScale: geometry.currentScale,
        targetScale: PROFILE_FIELD_FOCUS_SCALE,
        minTranslation: geometry.constraints.left,
        maxTranslation: geometry.constraints.right,
      })
      const targetY = calculateProfileCanvasFocusTranslation({
        viewportCenter: viewportCenterY,
        formCenter: formCenterY,
        fieldCenter: fieldCenterYAfterScroll,
        currentTranslation: formY.get(),
        currentScale: geometry.currentScale,
        targetScale: PROFILE_FIELD_FOCUS_SCALE,
        minTranslation: geometry.constraints.top,
        maxTranslation: geometry.constraints.bottom,
      })
      const transition = shouldReduceMotion
        ? { duration: 0 }
        : { type: 'spring' as const, stiffness: 210, damping: 26, mass: 0.9 }
      animate(formX, targetX, transition)
      animate(formY, targetY, transition)
      animate(formScale, PROFILE_FIELD_FOCUS_SCALE, transition)
      return true
    },
    [draggableCanvas, formScale, formX, formY, measureCanvas, shouldReduceMotion]
  )

  const focusProfileSectionOverview = useCallback(
    (step: Exclude<OnboardingStep, 'review'>) => {
      if (!draggableCanvas) return false
      const form = formRef.current
      const section = form?.querySelector<HTMLElement>(`[data-profile-section="${step}"]`)
      const geometry = measureCanvas(1)
      if (!form || !section || !geometry) return false

      const sectionRect = section.getBoundingClientRect()
      const formCenterX = geometry.formRect.left + geometry.formRect.width / 2
      const formCenterY = geometry.formRect.top + geometry.formRect.height / 2
      const sectionCenterX = sectionRect.left + sectionRect.width / 2
      const sectionCenterY = sectionRect.top + sectionRect.height / 2
      const viewportCenterX =
        geometry.regionRect.left + (geometry.visibleRight - geometry.regionRect.left) / 2
      const viewportCenterY = geometry.regionRect.top + geometry.regionRect.height / 2
      const targetX = calculateProfileCanvasFocusTranslation({
        viewportCenter: viewportCenterX,
        formCenter: formCenterX,
        fieldCenter: sectionCenterX,
        currentTranslation: formX.get(),
        currentScale: geometry.currentScale,
        targetScale: 1,
        minTranslation: geometry.constraints.left,
        maxTranslation: geometry.constraints.right,
      })
      const targetY = calculateProfileCanvasFocusTranslation({
        viewportCenter: viewportCenterY,
        formCenter: formCenterY,
        fieldCenter: sectionCenterY,
        currentTranslation: formY.get(),
        currentScale: geometry.currentScale,
        targetScale: 1,
        minTranslation: geometry.constraints.top,
        maxTranslation: geometry.constraints.bottom,
      })
      const transition = shouldReduceMotion
        ? { duration: 0 }
        : { type: 'spring' as const, stiffness: 210, damping: 27, mass: 0.9 }
      animate(formX, targetX, transition)
      animate(formY, targetY, transition)
      animate(formScale, 1, transition)
      return true
    },
    [draggableCanvas, formScale, formX, formY, measureCanvas, shouldReduceMotion]
  )

  const pauseFollowing = useCallback(() => {
    setFollowUpdates(false)
    onFollowUpdatesChange?.(false)
  }, [onFollowUpdatesChange])

  const zoomProfileCanvas = useCallback(
    (delta: number) => {
      if (!draggableCanvas || entranceActive) return
      pauseFollowing()
      const currentScale = formScale.get()
      const targetScale = Math.min(
        PROFILE_CANVAS_MAX_SCALE,
        Math.max(PROFILE_CANVAS_MIN_SCALE, Math.round((currentScale + delta) * 10) / 10)
      )
      if (targetScale === currentScale) return

      const geometry = measureCanvas(targetScale)
      const transition = shouldReduceMotion
        ? { duration: 0 }
        : { type: 'spring' as const, stiffness: 260, damping: 28, mass: 0.8 }
      if (geometry) {
        animate(
          formX,
          Math.min(geometry.constraints.right, Math.max(geometry.constraints.left, formX.get())),
          transition
        )
        animate(
          formY,
          Math.min(geometry.constraints.bottom, Math.max(geometry.constraints.top, formY.get())),
          transition
        )
      }
      animate(formScale, targetScale, transition)
    },
    [
      draggableCanvas,
      entranceActive,
      formScale,
      formX,
      formY,
      measureCanvas,
      pauseFollowing,
      shouldReduceMotion,
    ]
  )

  const resumeFollowing = useCallback(() => {
    setCameraFocusRequestKey((currentKey) => currentKey + 1)
    setFollowUpdates(true)
    onFollowUpdatesChange?.(true)
  }, [onFollowUpdatesChange])

  const handleFieldAnimationComplete = useCallback((fieldKey: string) => {
    setAnimationQueue((currentQueue) =>
      currentQueue[0] === fieldKey
        ? currentQueue.slice(1)
        : currentQueue.filter((queuedField) => queuedField !== fieldKey)
    )
  }, [])

  useEffect(() => {
    hasMountedRef.current = true
  }, [])

  useEffect(() => {
    if (!draggableCanvas) return
    const updateConstraints = () => {
      measureCanvas()
    }
    updateConstraints()
    window.addEventListener('resize', updateConstraints)
    const observer =
      typeof ResizeObserver === 'undefined' || !formRef.current
        ? null
        : new ResizeObserver(updateConstraints)
    if (observer && formRef.current) observer.observe(formRef.current)
    return () => {
      window.removeEventListener('resize', updateConstraints)
      observer?.disconnect()
    }
  }, [draggableCanvas, measureCanvas])

  useEffect(() => {
    if (
      followUpdatesRequestKey <= 0 ||
      handledFollowUpdatesRequestKeyRef.current === followUpdatesRequestKey
    ) {
      return
    }
    handledFollowUpdatesRequestKeyRef.current = followUpdatesRequestKey
    resumeFollowing()
  }, [followUpdatesRequestKey, resumeFollowing])

  useLayoutEffect(() => {
    if (pauseFollowRequestKey <= 0) return
    pauseFollowing()
  }, [pauseFollowRequestKey, pauseFollowing])

  useEffect(() => {
    const previousValues = previousFieldValuesRef.current
    const changedFields = changedProfileFields(previousValues, fieldValues)
    previousFieldValuesRef.current = fieldValues
    const scroller = scrollRef.current
    if (!scroller) return
    const visibleChangedFields = changedFields
      .map((fieldKey) => ({ fieldKey, element: profileFieldElement(scroller, fieldKey) }))
      .filter(
        (entry): entry is { fieldKey: string; element: HTMLElement } => entry.element !== null
      )
      .sort((left, right) => {
        const backendLeft = backendFieldOrder.get(left.fieldKey)
        const backendRight = backendFieldOrder.get(right.fieldKey)
        if (backendLeft !== undefined || backendRight !== undefined) {
          return (
            (backendLeft ?? Number.MAX_SAFE_INTEGER) - (backendRight ?? Number.MAX_SAFE_INTEGER)
          )
        }
        return (
          Number(left.element.dataset.animationOrder ?? 0) -
          Number(right.element.dataset.animationOrder ?? 0)
        )
      })
      .map(({ fieldKey }) => fieldKey)
    if (!visibleChangedFields.length) return
    setAnimationQueue((currentQueue) => [
      ...currentQueue,
      ...visibleChangedFields.filter((fieldKey) => !currentQueue.includes(fieldKey)),
    ])
  }, [backendFieldOrder, fieldValues])

  useLayoutEffect(() => {
    if (!followUpdates || entranceActive) return
    if (!activeFieldKey) {
      const focusedOverview =
        activeSection !== 'review' && focusProfileSectionOverview(activeSection)
      if (!focusedOverview) resetProfileCamera()
      return
    }

    let cancelled = false
    let frameId = 0
    let measuredFrames = 0
    const focusCurrentField = () => {
      if (cancelled) return
      const scroller = scrollRef.current
      const field = scroller ? profileFieldElement(scroller, activeFieldKey) : null
      const focused = draggableCanvas
        ? focusProfileCamera(activeFieldKey)
        : Boolean(scroller && field && scrollToProfileAnchor(scroller, field) >= 0)
      if (focused) return
      measuredFrames += 1
      if (measuredFrames < PROFILE_FOCUS_MEASURE_MAX_FRAMES) {
        frameId = window.requestAnimationFrame(focusCurrentField)
      }
    }

    focusCurrentField()
    return () => {
      cancelled = true
      window.cancelAnimationFrame(frameId)
    }
  }, [
    activeFieldKey,
    cameraFocusRequestKey,
    draggableCanvas,
    entranceActive,
    focusProfileCamera,
    focusProfileSectionOverview,
    followUpdates,
    resetProfileCamera,
    activeSection,
  ])

  useEffect(() => {
    if (!followUpdates || entranceActive) return
    if (reportedActiveFieldRef.current !== activeFieldKey) {
      reportedActiveFieldRef.current = activeFieldKey
      onActiveFieldChange?.(activeFieldKey)
    }
  }, [activeFieldKey, entranceActive, followUpdates, onActiveFieldChange])

  const animationContext = {
    animateUpdates: hasMountedRef.current,
    onFieldAnimationComplete: handleFieldAnimationComplete,
  }

  return (
    <ProfileAnimationContext.Provider value={animationContext}>
      <motion.form
        ref={formRef}
        aria-label={copy.formTitle}
        data-testid={draggableCanvas ? 'onboarding-draggable-form' : undefined}
        data-onboarding-entrance-stage={entranceActive ? entranceStage : undefined}
        drag={draggableCanvas && !entranceActive}
        dragConstraints={dragConstraints}
        dragElastic={0.04}
        dragMomentum={false}
        style={
          draggableCanvas
            ? {
                x: formX,
                y: formY,
                scale: formScale,
                transformOrigin: 'center center',
                backgroundColor: entranceActive ? 'transparent' : undefined,
                boxShadow:
                  entranceActive && entranceStage !== 'form' && entranceStage !== 'idle'
                    ? 'none'
                    : undefined,
              }
            : undefined
        }
        onDragStart={entranceActive ? undefined : pauseFollowing}
        className={`isolate flex h-auto min-h-full shrink-0 flex-col bg-white ${
          draggableCanvas
            ? 'relative z-10 w-full max-w-[82rem] cursor-grab touch-none overflow-hidden rounded-[24px] shadow-[0_1px_0_rgba(0,0,0,0.025)] active:cursor-grabbing'
            : ''
        }`}
        onSubmit={(event) => event.preventDefault()}
      >
        {draggableCanvas ? (
          <motion.div
            aria-hidden
            data-testid="onboarding-profile-surface"
            className="pointer-events-none absolute inset-0 z-0 bg-white"
            initial={entranceActive ? { opacity: 0 } : false}
            animate={{
              opacity:
                entranceActive && entranceStage !== 'form' && entranceStage !== 'idle' ? 0 : 1,
            }}
            transition={{
              duration: shouldReduceMotion ? 0 : 0.82,
              ease: [0.22, 1, 0.36, 1],
            }}
          />
        ) : null}
        <div className="relative z-10 flex shrink-0 items-start px-6 pb-5 pt-6">
          <motion.span
            data-testid="onboarding-profile-logo"
            className="inline-flex"
            initial={entranceActive ? { opacity: 0, scale: 0.88 } : false}
            animate={{
              opacity: entranceActive && entranceStage === 'positioning' ? 0 : 1,
              scale: entranceActive && entranceStage === 'positioning' ? 0.88 : 1,
            }}
            transition={{
              duration: shouldReduceMotion ? 0 : 0.62,
              ease: [0.22, 1, 0.36, 1],
            }}
          >
            <VestryLogo
              className="size-8 overflow-visible rounded-[9px]"
              imageClassName="-translate-x-[8px]"
            />
          </motion.span>
        </div>
        <motion.div
          ref={scrollRef}
          data-profile-scroll-surface
          aria-hidden={
            entranceActive && entranceStage !== 'form' && entranceStage !== 'idle'
              ? true
              : undefined
          }
          initial={entranceActive ? { opacity: 0 } : false}
          animate={{
            opacity: entranceActive && entranceStage !== 'form' && entranceStage !== 'idle' ? 0 : 1,
          }}
          transition={{
            duration: shouldReduceMotion ? 0 : 0.78,
            delay: entranceActive && entranceStage === 'form' ? 0.16 : 0,
            ease: [0.22, 1, 0.36, 1],
          }}
          className="relative z-10 overflow-visible"
          onWheel={pauseFollowing}
          onTouchMove={pauseFollowing}
        >
          <fieldset
            data-profile-section="baseline"
            data-current={sectionIsCurrent('baseline') || undefined}
            className="px-6 pb-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
          >
            <legend className="w-full border-b border-zinc-100 pb-2 text-[12px] font-medium text-zinc-800">
              {labels.baseline}
            </legend>
            <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Field
                label={copy.fields.preferredName}
                value={baseline.preferred_name}
                order={0}
                fieldKey="baseline.preferred_name"
                current={activeFieldKey === 'baseline.preferred_name'}
              />
              <CurrencyField
                label={copy.fields.currency}
                value={baseline.reporting_currency}
                order={1}
                fieldKey="baseline.reporting_currency"
                current={activeFieldKey === 'baseline.reporting_currency'}
              />
              <MoneyField
                label={labels.income}
                value={baseline.average_monthly_take_home_income}
                currency={reportingCurrency}
                order={2}
                fieldKey="baseline.average_monthly_take_home_income"
                activeFieldKey={activeFieldKey}
              />
              <MoneyField
                label={labels.spending}
                value={baseline.average_monthly_all_in_expenses}
                currency={reportingCurrency}
                order={3}
                fieldKey="baseline.average_monthly_all_in_expenses"
                activeFieldKey={activeFieldKey}
              />
              <Field
                label={labels.stability}
                value={localizedPreferenceValue(baseline.income_stability, locale)}
                order={4}
                fieldKey="baseline.income_stability"
                current={activeFieldKey === 'baseline.income_stability'}
              />
              <Field
                label={labels.fixed}
                value={tagPercentages['Fixed Expenses']}
                empty="—"
                order={5}
                fieldKey="baseline.fixed_percentage"
                current={activeFieldKey === 'baseline.fixed_percentage'}
              />
              <Field
                label={labels.daily}
                value={tagPercentages['Daily Expenses']}
                empty="—"
                order={6}
                fieldKey="baseline.daily_percentage"
                current={activeFieldKey === 'baseline.daily_percentage'}
              />
              <Field
                label={labels.unexpected}
                value={tagPercentages['Unexpected Expenses']}
                empty="—"
                order={7}
                fieldKey="baseline.unexpected_percentage"
                current={activeFieldKey === 'baseline.unexpected_percentage'}
              />
            </dl>
          </fieldset>
          <fieldset
            data-profile-section="profile"
            data-current={sectionIsCurrent('profile') || undefined}
            aria-labelledby="onboarding-profile-heading"
            className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
          >
            <h3
              id="onboarding-profile-heading"
              className="border-b border-zinc-100 pb-2 text-[12px] font-medium text-zinc-800"
            >
              {copy.aboutMe}
            </h3>
            <dl className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Field
                label={labels.ageBand}
                value={localizedPreferenceValue(profile.age_band, locale)}
                order={8}
                fieldKey="profile.age_band"
                current={activeFieldKey === 'profile.age_band'}
              />
              <Field
                label={labels.employment}
                value={localizedPreferenceValue(profile.employment_status, locale)}
                order={9}
                fieldKey="profile.employment_status"
                current={activeFieldKey === 'profile.employment_status'}
              />
              <Field
                label={copy.fields.riskPosture}
                value={localizedPreferenceValue(profile.risk_posture, locale)}
                order={10}
                fieldKey="profile.risk_posture"
                current={activeFieldKey === 'profile.risk_posture'}
              />
              <Field
                label={labels.goal}
                value={profile.primary_financial_goal}
                order={11}
                fieldKey="profile.primary_financial_goal"
                current={activeFieldKey === 'profile.primary_financial_goal'}
              />
              <Field
                label={labels.household}
                value={localizedListValue(profile.household_responsibilities, locale)}
                order={12}
                fieldKey="profile.household_responsibilities"
                current={activeFieldKey === 'profile.household_responsibilities'}
              />
              <Field
                label={labels.offLedgerAssets}
                value={localizedListValue(profile.off_ledger_assets, locale)}
                order={13}
                fieldKey="profile.off_ledger_assets"
                current={activeFieldKey === 'profile.off_ledger_assets'}
              />
              <Field
                label={labels.housing}
                value={localizedPreferenceValue(profile.housing_status, locale)}
                order={14}
                fieldKey="profile.housing_status"
                current={activeFieldKey === 'profile.housing_status'}
              />
            </dl>
          </fieldset>
          {stageIsAvailable('accounts') ? (
            <fieldset
              data-profile-section="accounts"
              data-current={sectionIsCurrent('accounts') || undefined}
              aria-labelledby="onboarding-accounts-heading"
              className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
            >
              <h3
                id="onboarding-accounts-heading"
                className="border-b border-zinc-100 pb-2 text-[12px] font-medium text-zinc-800"
              >
                {copy.accounts}
              </h3>
              <div className="mt-2 space-y-3">
                <div className="py-4 first:pt-0">
                  <p className="mb-3 text-[11px] font-medium text-zinc-500">{labels.cashAssets}</p>
                  <div className="space-y-4">
                    {(cashAccounts.length ? cashAccounts : [{}]).map((account, index) => (
                      <dl
                        key={`cash-account-${index}`}
                        data-profile-account-row="cash"
                        className="grid grid-cols-2 gap-3"
                      >
                        <Field
                          label={copy.fields.accounts[1]}
                          value={account.name}
                          order={12 + index * 4}
                          fieldKey={`accounts.cash.${index}.name`}
                          current={activeFieldKey === `accounts.cash.${index}.name`}
                        />
                        <MoneyField
                          label={labels.balance}
                          value={account.balance}
                          currency={account.currency_code}
                          order={14 + index * 4}
                          fieldKey={`accounts.cash.${index}.balance`}
                          currencyFieldKey={`accounts.cash.${index}.currency_code`}
                          currencyOrder={15 + index * 4}
                          activeFieldKey={activeFieldKey}
                        />
                      </dl>
                    ))}
                  </div>
                </div>
                <div className="py-4">
                  <p className="mb-3 text-[11px] font-medium text-zinc-500">
                    {labels.cardLiabilities}
                  </p>
                  <div className="space-y-4">
                    {(creditCards.length ? creditCards : [{}]).map((card, index) => (
                      <dl
                        key={`credit-card-${index}`}
                        data-profile-account-row="card"
                        className="grid grid-cols-5 gap-3"
                      >
                        <Field
                          label={copy.fields.accounts[1]}
                          value={card.name}
                          empty={
                            accounts.has_credit_cards === false ? localizedEmptyValue(locale) : ''
                          }
                          order={32 + index * 4}
                          fieldKey={`accounts.cards.${index}.name`}
                          current={activeFieldKey === `accounts.cards.${index}.name`}
                        />
                        <Field
                          label={labels.cardNetwork}
                          value={localizedPreferenceValue(card.card_network, locale)}
                          order={33 + index * 5}
                          fieldKey={`accounts.cards.${index}.network`}
                          current={activeFieldKey === `accounts.cards.${index}.network`}
                        />
                        <Field
                          label={labels.last4}
                          value={card.card_last4}
                          order={34 + index * 5}
                          fieldKey={`accounts.cards.${index}.last4`}
                          current={activeFieldKey === `accounts.cards.${index}.last4`}
                        />
                        <MoneyField
                          label={labels.exposure}
                          value={card.bank_total_exposure}
                          currency={card.currency_code || reportingCurrency}
                          order={35 + index * 5}
                          fieldKey={`accounts.cards.${index}.exposure`}
                          activeFieldKey={activeFieldKey}
                        />
                        <MoneyField
                          label={labels.creditLimit}
                          value={card.credit_limit}
                          currency={card.currency_code || reportingCurrency}
                          order={36 + index * 5}
                          fieldKey={`accounts.cards.${index}.limit`}
                          activeFieldKey={activeFieldKey}
                        />
                      </dl>
                    ))}
                  </div>
                </div>
                <div className="py-4">
                  <p className="mb-3 text-[11px] font-medium text-zinc-500">
                    {labels.installments}
                  </p>
                  {installments.length ? (
                    <div className="space-y-4">
                      {installments.map((installment, index) => (
                        <dl
                          key={`installment-${index}`}
                          data-profile-account-row="installment"
                          className="grid grid-cols-3 gap-3"
                        >
                          <Field
                            label={labels.name}
                            value={installment.name}
                            order={48 + index * 3}
                            fieldKey={`accounts.installments.${index}.name`}
                            current={activeFieldKey === `accounts.installments.${index}.name`}
                          />
                          <MoneyField
                            label={labels.totalRepayment}
                            value={installment.amount}
                            currency={
                              cardCurrencyByDraftId.get(
                                textValue(installment.credit_card_draft_id)
                              ) || reportingCurrency
                            }
                            order={49 + index * 3}
                            fieldKey={`accounts.installments.${index}.total`}
                            activeFieldKey={activeFieldKey}
                          />
                          <Field
                            label={labels.installmentProgress}
                            value={`${textValue(installment.installments_paid)}/${textValue(installment.installments_total)}`}
                            order={50 + index * 3}
                            fieldKey={`accounts.installments.${index}.progress`}
                            current={activeFieldKey === `accounts.installments.${index}.progress`}
                          />
                        </dl>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[12px] text-zinc-400">{localizedEmptyValue(locale)}</p>
                  )}
                </div>
                <div className="py-4">
                  <p className="mb-3 text-[11px] font-medium text-zinc-500">
                    {labels.subscriptions}
                  </p>
                  {subscriptions.length || accounts.has_subscriptions !== false ? (
                    <div className="space-y-4">
                      {(subscriptions.length ? subscriptions : [{}]).map((subscription, index) => (
                        <dl
                          key={`subscription-${index}`}
                          data-profile-account-row="subscription"
                          className="grid grid-cols-5 gap-3"
                        >
                          <Field
                            label={labels.name}
                            value={subscription.name}
                            order={64 + index * 5}
                            fieldKey={`accounts.subscriptions.${index}.name`}
                            current={activeFieldKey === `accounts.subscriptions.${index}.name`}
                          />
                          <MoneyField
                            label={labels.amount}
                            value={subscription.amount}
                            currency={subscription.currency || reportingCurrency}
                            order={65 + index * 5}
                            fieldKey={`accounts.subscriptions.${index}.amount`}
                            currencyFieldKey={`accounts.subscriptions.${index}.currency`}
                            currencyOrder={66 + index * 5}
                            activeFieldKey={activeFieldKey}
                          />
                          <Field
                            label={labels.frequency}
                            value={localizedPreferenceValue(
                              subscription.schedule?.frequency,
                              locale
                            )}
                            order={67 + index * 5}
                            fieldKey={`accounts.subscriptions.${index}.schedule`}
                            current={activeFieldKey === `accounts.subscriptions.${index}.schedule`}
                          />
                          <Field
                            label={labels.billingDate}
                            value={subscription.schedule?.effective_from}
                            order={68 + index * 5}
                            fieldKey={`accounts.subscriptions.${index}.schedule_effective_from`}
                            current={
                              activeFieldKey ===
                              `accounts.subscriptions.${index}.schedule_effective_from`
                            }
                          />
                          <Field
                            label={labels.chargedAccount}
                            value={accountNameByDraftId.get(
                              textValue(subscription.account_draft_id)
                            )}
                            order={69 + index * 5}
                            fieldKey={`accounts.subscriptions.${index}.account`}
                            current={activeFieldKey === `accounts.subscriptions.${index}.account`}
                          />
                        </dl>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[12px] text-zinc-400">{localizedEmptyValue(locale)}</p>
                  )}
                </div>
              </div>
            </fieldset>
          ) : (
            <LockedSection
              title={copy.accounts}
              label={copy.locked}
              fields={copy.fields.accounts}
            />
          )}
          {stageIsAvailable('categories') ? (
            <fieldset
              data-profile-section="categories"
              data-current={sectionIsCurrent('categories') || undefined}
              aria-labelledby="onboarding-categories-heading"
              className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
            >
              <h3
                id="onboarding-categories-heading"
                className="border-b border-zinc-100 pb-2 text-[12px] font-medium text-zinc-800"
              >
                {copy.categories}
              </h3>
              <dl className="mt-2 grid grid-cols-5 gap-3">
                <Field
                  label={labels.hierarchy}
                  value={localizedPreferenceValue(categories.hierarchy_mode, locale)}
                  order={60}
                  fieldKey="categories.hierarchy_mode"
                  current={activeFieldKey === 'categories.hierarchy_mode'}
                />
                <Field
                  label={labels.categoryCount}
                  value={categoryRows.length}
                  order={61}
                  fieldKey="categories.count"
                  current={activeFieldKey === 'categories.count'}
                />
              </dl>
              <CategoryTree rows={categoryRows} activeFieldKey={activeFieldKey} locale={locale} />
            </fieldset>
          ) : (
            <LockedSection
              title={copy.categories}
              label={copy.locked}
              fields={copy.fields.categories}
            />
          )}
          {stageIsAvailable('budget') ? (
            <fieldset
              data-profile-section="budget"
              data-current={sectionIsCurrent('budget') || undefined}
              aria-labelledby="onboarding-budget-heading"
              className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
            >
              <h3
                id="onboarding-budget-heading"
                className="border-b border-zinc-100 pb-2 text-[12px] font-medium text-zinc-800"
              >
                {copy.budget}
              </h3>
              <dl className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Field
                  label={labels.effectiveMonth}
                  value={budget.month}
                  order={100}
                  fieldKey="budget.month"
                  current={activeFieldKey === 'budget.month'}
                />
                <MoneyField
                  label={labels.savings}
                  value={budget.planned_monthly_savings}
                  currency={budgetCurrency}
                  order={102}
                  fieldKey="budget.planned_monthly_savings"
                  currencyFieldKey="budget.currency"
                  currencyOrder={101}
                  activeFieldKey={activeFieldKey}
                />
                <MoneyField
                  label={labels.ordinaryBudget}
                  value={budget.ordinary_expense_budget}
                  currency={budgetCurrency}
                  order={103}
                  fieldKey="budget.ordinary_expense_budget"
                  activeFieldKey={activeFieldKey}
                />
                <Field
                  label={labels.allocationCount}
                  value={categoryAllocations.length}
                  order={104}
                  fieldKey="budget.category_allocation_count"
                  current={activeFieldKey === 'budget.category_allocation_count'}
                />
              </dl>
            </fieldset>
          ) : (
            <LockedSection title={copy.budget} label={copy.locked} fields={copy.fields.budget} />
          )}
        </motion.div>
      </motion.form>
      {draggableCanvas && !entranceActive ? (
        <div
          data-testid="onboarding-canvas-zoom-controls"
          className="absolute bottom-6 left-6 z-20 inline-flex h-9 select-none items-center overflow-hidden rounded-full bg-white/95 shadow-[0_0_0_1px_rgba(0,0,0,0.08),0_10px_28px_-14px_rgba(0,0,0,0.32)] backdrop-blur-sm xl:bottom-8 xl:left-12"
        >
          <button
            type="button"
            aria-label={labels.zoomOut}
            className="inline-flex size-9 items-center justify-center text-zinc-500 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 focus-visible:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-400 active:scale-95"
            onClick={() => zoomProfileCanvas(-PROFILE_CANVAS_ZOOM_STEP)}
          >
            <HugeiconsIcon icon={MinusSignIcon} size={14} strokeWidth={1.8} aria-hidden />
          </button>
          <span aria-hidden className="h-4 w-px bg-zinc-200" />
          <button
            type="button"
            aria-label={labels.zoomIn}
            className="inline-flex size-9 items-center justify-center text-zinc-500 transition-[background-color,color,transform] hover:bg-zinc-100 hover:text-zinc-900 focus-visible:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-zinc-400 active:scale-95"
            onClick={() => zoomProfileCanvas(PROFILE_CANVAS_ZOOM_STEP)}
          >
            <HugeiconsIcon icon={PlusSignIcon} size={14} strokeWidth={1.8} aria-hidden />
          </button>
        </div>
      ) : null}
    </ProfileAnimationContext.Provider>
  )
}
