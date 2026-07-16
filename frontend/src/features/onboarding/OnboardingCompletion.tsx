import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import type {
  OnboardingHealthMetric,
  OnboardingLocale,
  OnboardingState,
  OnboardingStep,
} from './types'

export const ONBOARDING_COMPLETION_SCENE_MS = 1_700

export type OnboardingCompletionScene = {
  key: string
  label: string
  value: string
}

const STEP_LABELS: Record<'en' | 'zh-Hans' | 'zh-Hant', Record<OnboardingStep, string>> = {
  en: {
    baseline: 'Cash flow baseline',
    profile: 'About me',
    accounts: 'Accounts',
    categories: 'Categories',
    budget: 'Budget',
    review: 'Final review',
  },
  'zh-Hans': {
    baseline: '现金流基线',
    profile: '关于我',
    accounts: '账户',
    categories: '分类',
    budget: '预算',
    review: '最终确认',
  },
  'zh-Hant': {
    baseline: '現金流基線',
    profile: '關於我',
    accounts: '帳戶',
    categories: '分類',
    budget: '預算',
    review: '最終確認',
  },
}

const COMPLETION_COPY = {
  en: {
    confirmed: 'Confirmed',
    enter: 'Enter Vestry',
    firstAction: 'First action',
    savingsRate: 'Savings rate',
    cashCoverage: 'Cash coverage',
    debtService: 'Debt service ratio',
    months: 'months',
    sources: {
      user_estimate: 'User estimate',
      exact_balance: 'Exact balance',
      planned_value: 'Planned value',
      mixed_derived: 'Derived',
      ledger: 'Ledger',
    },
  },
  'zh-Hans': {
    confirmed: '已确认',
    enter: '进入 Vestry',
    firstAction: '第一项行动',
    savingsRate: '储蓄率',
    cashCoverage: '现金可覆盖月数',
    debtService: '债务偿付比例',
    months: '个月',
    sources: {
      user_estimate: '用户估算',
      exact_balance: '精确余额',
      planned_value: '计划值',
      mixed_derived: '混合推导',
      ledger: '账本',
    },
  },
  'zh-Hant': {
    confirmed: '已確認',
    enter: '進入 Vestry',
    firstAction: '第一項行動',
    savingsRate: '儲蓄率',
    cashCoverage: '現金可覆蓋月數',
    debtService: '債務償付比例',
    months: '個月',
    sources: {
      user_estimate: '用戶估算',
      exact_balance: '精確餘額',
      planned_value: '計劃值',
      mixed_derived: '混合推導',
      ledger: '帳本',
    },
  },
} as const

const METRIC_CANDIDATES = [
  {
    id: 'savings-rate',
    keys: ['current_savings_rate', 'savings_rate', 'planned_savings_rate'],
    label: 'savingsRate' as const,
    format: 'percentage' as const,
  },
  {
    id: 'cash-coverage',
    keys: [
      'normal_expense_coverage_months',
      'cash_coverage_months',
      'overall_expense_coverage_months',
    ],
    label: 'cashCoverage' as const,
    format: 'months' as const,
  },
  {
    id: 'debt-service',
    keys: ['debt_service_ratio', 'installment_income_share', 'card_utilization_rate'],
    label: 'debtService' as const,
    format: 'percentage' as const,
  },
]

const ACTION_LABELS = {
  en: {
    cash_flow_deficit: 'Restore positive monthly cash flow',
    credit_card_pressure: 'Reduce credit card pressure',
    cash_coverage: 'Build your cash reserve',
    budget_infeasible: 'Rebalance your monthly budget',
    low_savings_rate: 'Increase your savings rate',
    review_insurance_coverage: 'Review insurance coverage',
    income_concentration: 'Reduce income concentration risk',
    maintain_course: 'Maintain your current course',
  },
  'zh-Hans': {
    cash_flow_deficit: '恢复正向月度现金流',
    credit_card_pressure: '降低信用卡压力',
    cash_coverage: '建立现金储备',
    budget_infeasible: '重新平衡月度预算',
    low_savings_rate: '提高储蓄率',
    review_insurance_coverage: '检查保险保障',
    income_concentration: '降低收入集中风险',
    maintain_course: '保持当前节奏',
  },
  'zh-Hant': {
    cash_flow_deficit: '恢復正向月度現金流',
    credit_card_pressure: '降低信用卡壓力',
    cash_coverage: '建立現金儲備',
    budget_infeasible: '重新平衡月度預算',
    low_savings_rate: '提高儲蓄率',
    review_insurance_coverage: '檢查保險保障',
    income_concentration: '降低收入集中風險',
    maintain_course: '保持當前節奏',
  },
} as const

function supportedLocale(locale: OnboardingLocale): keyof typeof COMPLETION_COPY {
  if (locale === 'zh-Hans' || locale === 'zh-Hant') return locale
  return 'en'
}

function humanize(value: string): string {
  return value.replace(/[_-]+/g, ' ').replace(/\b[a-z]/g, (character) => character.toUpperCase())
}

function metricSourceLabel(source: string, locale: keyof typeof COMPLETION_COPY): string {
  const sources = COMPLETION_COPY[locale].sources as Record<string, string>
  return sources[source] ?? humanize(source)
}

function formatMetricValue(
  value: number | null,
  format: 'percentage' | 'months',
  locale: keyof typeof COMPLETION_COPY
): string {
  if (value === null || !Number.isFinite(value)) return '—'
  const number = new Intl.NumberFormat(locale === 'en' ? 'en-HK' : locale, {
    maximumFractionDigits: 2,
  })
  if (format === 'percentage') return `${number.format(value * 100)}%`
  return `${number.format(value)} ${COMPLETION_COPY[locale].months}`
}

function findMetric(
  metrics: Record<string, OnboardingHealthMetric>,
  keys: string[]
): [string, OnboardingHealthMetric] | null {
  for (const key of keys) {
    const metric = metrics[key]
    if (metric) return [key, metric]
  }
  return null
}

export function buildOnboardingCompletionScenes(
  state: OnboardingState,
  requestedLocale: OnboardingLocale
): OnboardingCompletionScene[] {
  const locale = supportedLocale(requestedLocale)
  const copy = COMPLETION_COPY[locale]
  const stages = state.steps.map((step) => ({
    key: `stage-${step.step}`,
    label: STEP_LABELS[locale][step.step],
    value: step.status === 'confirmed' ? copy.confirmed : humanize(step.status),
  }))
  const metrics = state.initialHealthSnapshot?.metrics ?? {}
  const metricScenes = METRIC_CANDIDATES.flatMap((definition) => {
    const match = findMetric(metrics, definition.keys)
    if (!match) return []
    const [, metric] = match
    return [
      {
        key: `metric-${definition.id}`,
        label: `${copy[definition.label]} · ${metricSourceLabel(metric.source, locale)}`,
        value: formatMetricValue(metric.value, definition.format, locale),
      },
    ]
  })
  const action = state.initialHealthSnapshot?.first_action?.risk
  const actionLabels = ACTION_LABELS[locale] as Record<string, string>
  const actionScene = action
    ? [
        {
          key: 'first-action',
          label: copy.firstAction,
          value: actionLabels[action] ?? humanize(action),
        },
      ]
    : []

  return [...stages, ...metricScenes, ...actionScene]
}

export function OnboardingCompletion({
  state,
  locale,
  sceneDurationMs = ONBOARDING_COMPLETION_SCENE_MS,
}: {
  state: OnboardingState
  locale: OnboardingLocale
  sceneDurationMs?: number
}) {
  const shouldReduceMotion = useReducedMotion()
  const scenes = useMemo(() => buildOnboardingCompletionScenes(state, locale), [locale, state])
  const [sceneIndex, setSceneIndex] = useState(0)
  const completionLocale = supportedLocale(locale)
  const currentScene = scenes[sceneIndex] ?? null

  useEffect(() => {
    if (shouldReduceMotion) {
      setSceneIndex(scenes.length)
      return
    }
    if (sceneIndex >= scenes.length) return
    const timer = window.setTimeout(() => {
      setSceneIndex((current) => Math.min(current + 1, scenes.length))
    }, sceneDurationMs)
    return () => window.clearTimeout(timer)
  }, [sceneDurationMs, sceneIndex, scenes.length, shouldReduceMotion])

  const transition = {
    duration: shouldReduceMotion ? 0 : 0.62,
    ease: [0.22, 1, 0.36, 1] as const,
  }

  return (
    <main
      data-testid="onboarding-completion"
      className="relative flex h-full min-h-screen w-full items-center justify-center overflow-hidden bg-white px-8 text-zinc-900"
    >
      <div aria-live="polite" className="relative h-40 w-full max-w-4xl">
        <AnimatePresence>
          {currentScene ? (
            <motion.section
              key={currentScene.key}
              data-testid="onboarding-completion-scene"
              initial={{ opacity: 0, filter: 'blur(18px)', scale: 0.985 }}
              animate={{ opacity: 1, filter: 'blur(0px)', scale: 1 }}
              exit={{ opacity: 0, filter: 'blur(18px)', scale: 1.015 }}
              transition={transition}
              className="absolute inset-0 flex flex-col items-center justify-center text-center"
            >
              <p className="text-[12px] font-medium leading-5 text-zinc-400">
                {currentScene.label}
              </p>
              <h1 className="mt-3 max-w-3xl text-[32px] font-light leading-[1.12] tracking-[-0.045em] text-zinc-950">
                {currentScene.value}
              </h1>
            </motion.section>
          ) : (
            <motion.div
              key="enter-vestry"
              initial={{ opacity: 0, filter: 'blur(18px)', scale: 0.985 }}
              animate={{ opacity: 1, filter: 'blur(0px)', scale: 1 }}
              transition={transition}
              className="absolute inset-0 flex items-center justify-center"
            >
              <Link
                to="/chat"
                className="inline-flex h-11 items-center justify-center rounded-full bg-zinc-950 px-6 text-[13px] font-medium text-white shadow-[0_14px_36px_-18px_rgba(24,24,27,0.7)] transition-[transform,background-color] duration-200 hover:scale-[1.02] hover:bg-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-4 active:scale-[0.98]"
              >
                {COMPLETION_COPY[completionLocale].enter}
              </Link>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </main>
  )
}
