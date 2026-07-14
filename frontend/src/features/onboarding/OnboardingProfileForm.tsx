import { VestryLogo } from '@/components/brand/VestryLogo'
import { LockIcon, Navigation03Icon } from '@hugeicons/core-free-icons'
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
import { Link } from 'react-router-dom'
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
  const scaledFormWidth = Math.max(formWidth, 640) * Math.max(1, scale)
  const scaledFormHeight = Math.max(formHeight, 480) * Math.max(1, scale)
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
  const baseline = stageDraft(state, 'baseline')
  const profile = stageDraft(state, 'profile')
  const accounts = stageDraft(state, 'accounts')
  const categories = stageDraft(state, 'categories')
  const budget = stageDraft(state, 'budget')
  const tagPercentages = asRecord(baseline.expense_tag_percentages)
  const cashAccounts = asRecords(accounts.cash_accounts)
  const creditCards = asRecords(accounts.credit_cards)
  const installments = asRecords(accounts.installments)
  const categoryRows = asRecords(categories.categories)
  const categoryAllocations = asRecords(budget.category_allocations)
  const tagAllocations = asRecords(budget.tag_allocations)
  const values: Record<string, string> = {
    'baseline.preferred_name': textValue(baseline.preferred_name),
    'baseline.reporting_currency': textValue(baseline.reporting_currency),
    'baseline.average_monthly_take_home_income': textValue(
      baseline.average_monthly_take_home_income
    ),
    'baseline.average_monthly_all_in_expenses': textValue(baseline.average_monthly_all_in_expenses),
    'baseline.income_stability': textValue(baseline.income_stability),
    'baseline.fixed_percentage': textValue(tagPercentages['Fixed Expenses']),
    'baseline.daily_percentage': textValue(tagPercentages['Daily Expenses']),
    'baseline.unexpected_percentage': textValue(tagPercentages['Unexpected Expenses']),
    'profile.age_band': textValue(profile.age_band),
    'profile.employment_status': textValue(profile.employment_status),
    'profile.risk_posture': textValue(profile.risk_posture),
    'profile.primary_financial_goal': textValue(profile.primary_financial_goal),
    'accounts.cash_count': textValue(cashAccounts.length || ''),
    'accounts.card_count': textValue(creditCards.length || ''),
    'accounts.installment_count': textValue(installments.length || ''),
    'categories.hierarchy_mode': textValue(categories.hierarchy_mode),
    'categories.count': textValue(categoryRows.length || ''),
    'budget.month': textValue(budget.month),
    'budget.currency': textValue(budget.currency),
    'budget.planned_monthly_savings': textValue(budget.planned_monthly_savings),
    'budget.ordinary_expense_budget': textValue(budget.ordinary_expense_budget),
    'budget.category_allocation_count': textValue(categoryAllocations.length || ''),
    'budget.tag_allocation_count': textValue(tagAllocations.length || ''),
  }

  cashAccounts.forEach((account, index) => {
    values[`accounts.cash.${index}.name`] = textValue(account.name)
    values[`accounts.cash.${index}.subtype`] = textValue(account.subtype)
    values[`accounts.cash.${index}.balance`] = textValue(account.balance)
    values[`accounts.cash.${index}.currency_code`] = textValue(account.currency_code)
    values[`accounts.cash.${index}.balance_as_of`] = textValue(account.balance_as_of)
  })
  creditCards.forEach((card, index) => {
    values[`accounts.cards.${index}.name`] = textValue(card.name)
    values[`accounts.cards.${index}.exposure`] = textValue(card.bank_total_exposure)
    values[`accounts.cards.${index}.limit`] = textValue(card.credit_limit)
    values[`accounts.cards.${index}.repayment`] = textValue(card.repayment_behavior)
  })
  installments.forEach((installment, index) => {
    values[`accounts.installments.${index}.name`] = textValue(installment.name)
    values[`accounts.installments.${index}.total`] = textValue(
      installment.original_total_repayment_amount
    )
    values[`accounts.installments.${index}.progress`] = `${textValue(
      installment.installments_paid
    )}/${textValue(installment.installments_total)}`
  })
  categoryRows.forEach((category, index) => {
    values[`categories.item.${index}`] = textValue(category.name)
  })
  state.steps.forEach((step) => {
    values[`review.stage.${step.step}`] = textValue(step.status)
  })
  Object.entries(state.initialHealthSnapshot?.metrics ?? {}).forEach(([metric, detail]) => {
    values[`review.metric.${metric}`] = textValue(detail.value)
  })
  values['review.first_action'] = textValue(state.initialHealthSnapshot?.first_action?.risk)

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

function LockedSection({
  title,
  fields,
  label,
}: { title: string; fields: string[]; label: string }) {
  return (
    <fieldset className="px-6 py-6 opacity-35 transition-opacity duration-300">
      <legend className="sr-only">{title}</legend>
      <div className="flex items-center justify-between gap-3">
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
  showCurrentControl = true,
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
  showCurrentControl?: boolean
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
  const categoryRows = asRecords(categories.categories)
  const categoryAllocations = asRecords(budget.category_allocations)
  const tagAllocations = asRecords(budget.tag_allocations)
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
  const activeSection = state.status === 'completed' ? 'review' : (state.currentStep ?? 'review')
  const sectionIsCurrent = (step: OnboardingStep) => activeSection === step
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
          cashAssets: '现金类资产',
          cardLiabilities: '信用卡负债',
          installments: '分期',
          accountType: '账户类型',
          balance: '精确余额',
          balanceDate: '余额日期',
          exposure: '总占用额',
          creditLimit: '信用额度',
          repayment: '还款行为',
          hierarchy: '分类层级',
          categoryCount: '分类数量',
          effectiveMonth: '生效月份',
          savings: '计划每月储蓄',
          ordinaryBudget: '普通支出预算',
          allocationCount: '分类预算项',
          tagAllocationCount: 'Tag 预算项',
          review: '最终确认与财务体检',
          enter: '进入 Vestry',
          firstAction: '第一项行动',
          stageStatus: '阶段状态',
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
            cashAssets: '現金類資產',
            cardLiabilities: '信用卡負債',
            installments: '分期',
            accountType: '帳戶類型',
            balance: '精確餘額',
            balanceDate: '餘額日期',
            exposure: '總佔用額',
            creditLimit: '信用額度',
            repayment: '還款行為',
            hierarchy: '分類層級',
            categoryCount: '分類數量',
            effectiveMonth: '生效月份',
            savings: '計劃每月儲蓄',
            ordinaryBudget: '普通支出預算',
            allocationCount: '分類預算項',
            tagAllocationCount: 'Tag 預算項',
            review: '最終確認與財務體檢',
            enter: '進入 Vestry',
            firstAction: '第一項行動',
            stageStatus: '階段狀態',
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
            cashAssets: 'Cash assets',
            cardLiabilities: 'Credit card liabilities',
            installments: 'Installments',
            accountType: 'Account type',
            balance: 'Exact balance',
            balanceDate: 'Balance date',
            exposure: 'Total exposure',
            creditLimit: 'Credit limit',
            repayment: 'Repayment behavior',
            hierarchy: 'Category hierarchy',
            categoryCount: 'Category count',
            effectiveMonth: 'Effective month',
            savings: 'Planned monthly savings',
            ordinaryBudget: 'Ordinary expense budget',
            allocationCount: 'Category allocations',
            tagAllocationCount: 'Tag allocations',
            review: 'Final review and financial check-up',
            enter: 'Enter Vestry',
            firstAction: 'First action',
            stageStatus: 'Stage status',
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
      return { constraints, formRect, regionRect, currentScale }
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

  const pauseFollowing = useCallback(() => {
    setFollowUpdates(false)
    onFollowUpdatesChange?.(false)
  }, [onFollowUpdatesChange])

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
      resetProfileCamera()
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
    followUpdates,
    resetProfileCamera,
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
        className={`isolate flex h-full min-h-0 flex-col bg-white ${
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
          className="relative z-10 min-h-0 flex-1 overflow-y-auto overscroll-contain scrollbar-hide"
          onWheel={pauseFollowing}
          onTouchMove={pauseFollowing}
        >
          <fieldset
            data-profile-section="baseline"
            data-current={sectionIsCurrent('baseline') || undefined}
            className="px-6 pb-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
          >
            <legend className="text-[12px] font-medium text-zinc-800">{labels.baseline}</legend>
            <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Field
                label={copy.fields.preferredName}
                value={baseline.preferred_name}
                order={0}
                fieldKey="baseline.preferred_name"
                current={activeFieldKey === 'baseline.preferred_name'}
              />
              <Field
                label={copy.fields.currency}
                value={baseline.reporting_currency}
                order={1}
                fieldKey="baseline.reporting_currency"
                current={activeFieldKey === 'baseline.reporting_currency'}
              />
              <Field
                label={labels.income}
                value={baseline.average_monthly_take_home_income}
                order={2}
                fieldKey="baseline.average_monthly_take_home_income"
                current={activeFieldKey === 'baseline.average_monthly_take_home_income'}
              />
              <Field
                label={labels.spending}
                value={baseline.average_monthly_all_in_expenses}
                order={3}
                fieldKey="baseline.average_monthly_all_in_expenses"
                current={activeFieldKey === 'baseline.average_monthly_all_in_expenses'}
              />
              <Field
                label={labels.stability}
                value={humanizePreferenceValue(baseline.income_stability)}
                order={4}
                fieldKey="baseline.income_stability"
                current={activeFieldKey === 'baseline.income_stability'}
              />
              <Field
                label={labels.fixed}
                value={tagPercentages['Fixed Expenses']}
                order={5}
                fieldKey="baseline.fixed_percentage"
                current={activeFieldKey === 'baseline.fixed_percentage'}
              />
              <Field
                label={labels.daily}
                value={tagPercentages['Daily Expenses']}
                order={6}
                fieldKey="baseline.daily_percentage"
                current={activeFieldKey === 'baseline.daily_percentage'}
              />
              <Field
                label={labels.unexpected}
                value={tagPercentages['Unexpected Expenses']}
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
            <h3 id="onboarding-profile-heading" className="text-[12px] font-medium text-zinc-800">
              {copy.aboutMe}
            </h3>
            <dl className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Field
                label={labels.ageBand}
                value={humanizePreferenceValue(profile.age_band)}
                order={8}
                fieldKey="profile.age_band"
                current={activeFieldKey === 'profile.age_band'}
              />
              <Field
                label={labels.employment}
                value={humanizePreferenceValue(profile.employment_status)}
                order={9}
                fieldKey="profile.employment_status"
                current={activeFieldKey === 'profile.employment_status'}
              />
              <Field
                label={copy.fields.riskPosture}
                value={humanizePreferenceValue(profile.risk_posture)}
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
                className="text-[12px] font-medium text-zinc-800"
              >
                {copy.accounts}
              </h3>
              <div className="mt-2 space-y-3">
                <div className="border-t border-zinc-100 py-4 first:border-t-0 first:pt-0">
                  <p className="mb-3 text-[11px] font-medium text-zinc-500">{labels.cashAssets}</p>
                  <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    {(cashAccounts.length ? cashAccounts : [{}]).flatMap((account, index) => [
                      <Field
                        key={`cash-name-${index}`}
                        label={copy.fields.accounts[1]}
                        value={account.name}
                        order={12 + index * 5}
                        fieldKey={`accounts.cash.${index}.name`}
                        current={activeFieldKey === `accounts.cash.${index}.name`}
                      />,
                      <Field
                        key={`cash-type-${index}`}
                        label={labels.accountType}
                        value={humanizePreferenceValue(account.subtype)}
                        order={13 + index * 5}
                        fieldKey={`accounts.cash.${index}.subtype`}
                        current={activeFieldKey === `accounts.cash.${index}.subtype`}
                      />,
                      <Field
                        key={`cash-balance-${index}`}
                        label={labels.balance}
                        value={account.balance}
                        order={14 + index * 5}
                        fieldKey={`accounts.cash.${index}.balance`}
                        current={activeFieldKey === `accounts.cash.${index}.balance`}
                      />,
                      <Field
                        key={`cash-currency-${index}`}
                        label={copy.fields.currency}
                        value={account.currency_code}
                        order={15 + index * 5}
                        fieldKey={`accounts.cash.${index}.currency_code`}
                        current={activeFieldKey === `accounts.cash.${index}.currency_code`}
                      />,
                      <Field
                        key={`cash-date-${index}`}
                        label={labels.balanceDate}
                        value={account.balance_as_of}
                        order={16 + index * 5}
                        fieldKey={`accounts.cash.${index}.balance_as_of`}
                        current={activeFieldKey === `accounts.cash.${index}.balance_as_of`}
                      />,
                    ])}
                  </dl>
                </div>
                <div className="border-t border-zinc-100 py-4">
                  <p className="mb-3 text-[11px] font-medium text-zinc-500">
                    {labels.cardLiabilities}
                  </p>
                  <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    {(creditCards.length ? creditCards : [{}]).flatMap((card, index) => [
                      <Field
                        key={`card-name-${index}`}
                        label={copy.fields.accounts[1]}
                        value={card.name}
                        empty={accounts.has_credit_cards === false ? 'None' : ''}
                        order={32 + index * 4}
                        fieldKey={`accounts.cards.${index}.name`}
                        current={activeFieldKey === `accounts.cards.${index}.name`}
                      />,
                      <Field
                        key={`card-exposure-${index}`}
                        label={labels.exposure}
                        value={card.bank_total_exposure}
                        order={33 + index * 4}
                        fieldKey={`accounts.cards.${index}.exposure`}
                        current={activeFieldKey === `accounts.cards.${index}.exposure`}
                      />,
                      <Field
                        key={`card-limit-${index}`}
                        label={labels.creditLimit}
                        value={card.credit_limit}
                        order={34 + index * 4}
                        fieldKey={`accounts.cards.${index}.limit`}
                        current={activeFieldKey === `accounts.cards.${index}.limit`}
                      />,
                      <Field
                        key={`card-repayment-${index}`}
                        label={labels.repayment}
                        value={humanizePreferenceValue(card.repayment_behavior)}
                        order={35 + index * 4}
                        fieldKey={`accounts.cards.${index}.repayment`}
                        current={activeFieldKey === `accounts.cards.${index}.repayment`}
                      />,
                    ])}
                  </dl>
                </div>
                {installments.length ? (
                  <div className="border-t border-zinc-100 py-4">
                    <p className="mb-3 text-[11px] font-medium text-zinc-500">
                      {labels.installments}
                    </p>
                    <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                      {installments.flatMap((installment, index) => [
                        <Field
                          key={`installment-name-${index}`}
                          label={copy.fields.goalTitle}
                          value={installment.name}
                          order={48 + index * 3}
                          fieldKey={`accounts.installments.${index}.name`}
                          current={activeFieldKey === `accounts.installments.${index}.name`}
                        />,
                        <Field
                          key={`installment-total-${index}`}
                          label={labels.exposure}
                          value={installment.original_total_repayment_amount}
                          order={49 + index * 3}
                          fieldKey={`accounts.installments.${index}.total`}
                          current={activeFieldKey === `accounts.installments.${index}.total`}
                        />,
                        <Field
                          key={`installment-progress-${index}`}
                          label={labels.stageStatus}
                          value={`${textValue(installment.installments_paid)}/${textValue(installment.installments_total)}`}
                          order={50 + index * 3}
                          fieldKey={`accounts.installments.${index}.progress`}
                          current={activeFieldKey === `accounts.installments.${index}.progress`}
                        />,
                      ])}
                    </dl>
                  </div>
                ) : null}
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
                className="text-[12px] font-medium text-zinc-800"
              >
                {copy.categories}
              </h3>
              <dl className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Field
                  label={labels.hierarchy}
                  value={humanizePreferenceValue(categories.hierarchy_mode)}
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
                {categoryRows.map((category, index) => (
                  <Field
                    key={textValue(category.draft_id) || `category-${index}`}
                    label={humanizePreferenceValue(category.category_type) || copy.categories}
                    value={category.name}
                    order={62 + index}
                    fieldKey={`categories.item.${index}`}
                    current={activeFieldKey === `categories.item.${index}`}
                  />
                ))}
              </dl>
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
              <h3 id="onboarding-budget-heading" className="text-[12px] font-medium text-zinc-800">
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
                <Field
                  label={copy.fields.currency}
                  value={budget.currency}
                  order={101}
                  fieldKey="budget.currency"
                  current={activeFieldKey === 'budget.currency'}
                />
                <Field
                  label={labels.savings}
                  value={budget.planned_monthly_savings}
                  order={102}
                  fieldKey="budget.planned_monthly_savings"
                  current={activeFieldKey === 'budget.planned_monthly_savings'}
                />
                <Field
                  label={labels.ordinaryBudget}
                  value={budget.ordinary_expense_budget}
                  order={103}
                  fieldKey="budget.ordinary_expense_budget"
                  current={activeFieldKey === 'budget.ordinary_expense_budget'}
                />
                <Field
                  label={labels.allocationCount}
                  value={categoryAllocations.length}
                  order={104}
                  fieldKey="budget.category_allocation_count"
                  current={activeFieldKey === 'budget.category_allocation_count'}
                />
                <Field
                  label={labels.tagAllocationCount}
                  value={tagAllocations.length}
                  order={105}
                  fieldKey="budget.tag_allocation_count"
                  current={activeFieldKey === 'budget.tag_allocation_count'}
                />
              </dl>
            </fieldset>
          ) : (
            <LockedSection title={copy.budget} label={copy.locked} fields={copy.fields.budget} />
          )}
          {stageIsAvailable('review') || state.status === 'completed' ? (
            <fieldset
              data-profile-section="review"
              data-current={activeSection === 'review' || undefined}
              aria-labelledby="onboarding-review-heading"
              className="px-6 py-6 opacity-35 transition-opacity duration-300 data-[current=true]:opacity-100"
            >
              <h3 id="onboarding-review-heading" className="text-[12px] font-medium text-zinc-800">
                {labels.review}
              </h3>
              <dl className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {state.steps.map((step, index) => (
                  <Field
                    key={step.step}
                    label={`${labels.stageStatus} · ${humanizePreferenceValue(step.step)}`}
                    value={humanizePreferenceValue(step.status)}
                    order={110 + index}
                    fieldKey={`review.stage.${step.step}`}
                    current={activeFieldKey === `review.stage.${step.step}`}
                  />
                ))}
                {Object.entries(state.initialHealthSnapshot?.metrics ?? {}).map(
                  ([metric, detail], index) => (
                    <Field
                      key={metric}
                      label={`${humanizePreferenceValue(metric)} · ${humanizePreferenceValue(detail.source)}`}
                      value={detail.value}
                      order={120 + index}
                      fieldKey={`review.metric.${metric}`}
                      current={activeFieldKey === `review.metric.${metric}`}
                    />
                  )
                )}
                {state.initialHealthSnapshot?.first_action ? (
                  <Field
                    label={labels.firstAction}
                    value={humanizePreferenceValue(state.initialHealthSnapshot.first_action.risk)}
                    order={140}
                    fieldKey="review.first_action"
                    current={activeFieldKey === 'review.first_action'}
                  />
                ) : null}
              </dl>
              {state.status === 'completed' ? (
                <Link
                  to="/chat"
                  className="mt-6 inline-flex h-9 items-center justify-center rounded-full bg-zinc-900 px-4 text-[11px] font-medium text-white"
                >
                  {labels.enter}
                </Link>
              ) : null}
            </fieldset>
          ) : null}
        </motion.div>
        {!entranceActive && showCurrentControl && !followUpdates ? (
          <button
            type="button"
            className="relative z-10 m-3 inline-flex h-9 items-center justify-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3 text-[11px] text-zinc-600 shadow-sm"
            onClick={resumeFollowing}
          >
            <HugeiconsIcon icon={Navigation03Icon} size={13} strokeWidth={1.8} aria-hidden />
            {copy.current}
          </button>
        ) : null}
      </motion.form>
    </ProfileAnimationContext.Provider>
  )
}
