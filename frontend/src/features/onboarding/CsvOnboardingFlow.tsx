import { InformationCircleIcon, PencilEdit02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  AnimatePresence,
  motion,
  useAnimationControls,
  useReducedMotion,
} from 'framer-motion'
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react'

import { VestryLogo } from '@/components/brand/VestryLogo'
import { AccountLabelWithLast4 } from '@/components/accounts/AccountLabelWithLast4'
import { DesktopApiKeysCard } from '@/components/desktop/DesktopApiKeysCard'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { AppearanceLinearSlider } from '@/components/ui/wealthsimple/AppearanceSliderParts.jsx'
import { cn } from '@/lib/utils'
import { UserApiError } from '@/lib/userClient'
import {
  CreateAccountMorphingFormSurface,
  type CreateAccountMorphingSubmitData,
} from '@/pages/AccountsPage/CreateAccountMorphingForm'
import currencyCodes from '@/shared/currency-codes.json'
import { currencyMoneyOptions } from '@/shared/currencyMoney'

import { CsvFileDropzone } from '../csv-import/CsvFileDropzone'
import { CsvImportAccountsConfirm } from '../csv-import/CsvImportAccountsConfirm'
import { CsvImportCategoriesConfirm } from '../csv-import/CsvImportCategoriesConfirm'
import type {
  CsvImportAccountConfirmation,
  CsvImportCategoryStrategy,
  CsvImportCategoryStrategyNode,
  CsvImportCategoryTreeNode,
  CsvImportSession,
} from '../csv-import/types'
import { NEW_USER_CHECKLIST_L2_BLUE_BACKGROUND } from '../guidance/checklistVisuals'
import { OnboardingCompletionInsights } from './OnboardingCompletionInsights'
import sourceBlankIllustration from './assets/source-blank.png'
import sourceImportIllustration from './assets/source-import.png'
import './onboarding-age-range.css'
import './onboarding-typography.css'

export type CsvOnboardingSource = 'csv' | 'manual'

export type CsvOnboardingStep =
  | 'profile-setup'
  | 'api-keys'
  | 'source'
  | 'upload'
  | 'accounts'
  | 'manual-account'
  | 'financial-picture'
  | 'profile'
  | 'categories'
  | 'review'
  | 'complete'

export type CsvOnboardingPrefill = {
  preferredName?: string
  ageBand?: string
  employmentStatus?: string
  fileName?: string
  dateRange?: string
  reportingCurrency?: string
  averageMonthlyIncome?: string
  averageMonthlyExpenses?: string
  incomeStability?: 'stable' | 'somewhat_variable' | 'highly_variable'
  cashFlowAvailability?: 'available' | 'partial' | 'unavailable'
  cashFlowCompleteMonths?: number
  cashFlowOmittedRows?: number
  accountImportSession?: CsvImportSession
  accountSummaries?: CsvOnboardingAccountSummary[]
  categories?: string[]
  categoryTree?: CsvImportCategoryTreeNode[]
  accounts?: CreateAccountMorphingSubmitData[]
}

export type CsvOnboardingAccountSummary = {
  name: string
  accountType: CreateAccountMorphingSubmitData['accountType']
  currencyCode: string
  balance?: number
  creditLimit?: number
  cardLast4?: string | null
}

export type CsvOnboardingValues = {
  source: CsvOnboardingSource
  preferredName: string
  profilePhoto: File | null
  accounts: CreateAccountMorphingSubmitData[]
  reportingCurrency: string
  averageMonthlyIncome: string
  averageMonthlyExpenses: string
  incomeStability: string
  ageBand: string
  employmentStatus: string
  categories: string[]
  categoryTree: CsvImportCategoryTreeNode[]
}

export type CsvOnboardingFlowProps = {
  initialSource?: CsvOnboardingSource
  initialStep?: CsvOnboardingStep
  initialFile?: File
  includeProfileSetup?: boolean
  accountEmail?: string
  prefill?: CsvOnboardingPrefill
  manualAccountPrefill?: Partial<CreateAccountMorphingSubmitData>
  onAnalyzeCsv?: (file: File) => Promise<CsvOnboardingPrefill>
  onConfirmCsvAccounts?: (
    accounts: CsvImportAccountConfirmation[]
  ) => CsvOnboardingPrefill | undefined | Promise<CsvOnboardingPrefill | undefined>
  onConfirmCsvCategories?: (
    payload: CsvOnboardingCategoryConfirmation
  ) => CsvOnboardingPrefill | undefined | Promise<CsvOnboardingPrefill | undefined>
  onCheckpoint?: (
    step: CsvOnboardingStep,
    values: CsvOnboardingValues,
    prefill?: CsvOnboardingPrefill
  ) => void | Promise<void>
  onComplete?: (values: CsvOnboardingValues) => void | Promise<void>
  onEnterApp?: () => void
}

export type CsvOnboardingCategoryConfirmation = {
  source: 'csv' | 'strategy'
  strategyId: string | null
  tree: CsvImportCategoryTreeNode[]
}

const CURRENCY_CODES = currencyCodes as string[]

const BASE_STEPS: CsvOnboardingStep[] = [
  'api-keys',
  'source',
  'manual-account',
  'categories',
  'financial-picture',
  'profile',
  'review',
]

const CSV_STEPS: CsvOnboardingStep[] = [
  'api-keys',
  'source',
  'upload',
  'accounts',
  'categories',
  'financial-picture',
  'profile',
  'review',
]

const expenseCategory = (
  name: string,
  children: CsvImportCategoryStrategyNode[] = []
): CsvImportCategoryStrategyNode => ({ name, category_type: 'expense', children })

const incomeCategory = (
  name: string,
  children: CsvImportCategoryStrategyNode[] = []
): CsvImportCategoryStrategyNode => ({ name, category_type: 'income', children })

const ONBOARDING_CATEGORY_TEMPLATES: CsvImportCategoryStrategy[] = [
  {
    id: 'essentials',
    name: 'Essentials',
    description: 'A compact setup for everyday income and spending.',
    tree: [
      expenseCategory('Housing'),
      expenseCategory('Food'),
      expenseCategory('Transport'),
      expenseCategory('Health'),
      expenseCategory('Lifestyle'),
      expenseCategory('Family'),
      expenseCategory('Travel'),
      incomeCategory('Income', [
        incomeCategory('Employment income'),
        incomeCategory('Business income'),
        incomeCategory('Investment income'),
      ]),
    ],
  },
  {
    id: 'detailed-lifestyle',
    name: 'Detailed lifestyle',
    description: 'More detail for day-to-day spending and income.',
    tree: [
      expenseCategory('Housing', [
        expenseCategory('Rent or mortgage'),
        expenseCategory('Utilities'),
        expenseCategory('Home maintenance'),
      ]),
      expenseCategory('Food', [expenseCategory('Groceries'), expenseCategory('Dining out')]),
      expenseCategory('Transport', [
        expenseCategory('Public transport'),
        expenseCategory('Ride hailing'),
        expenseCategory('Fuel and parking'),
      ]),
      expenseCategory('Health', [expenseCategory('Medical'), expenseCategory('Insurance')]),
      expenseCategory('Lifestyle', [
        expenseCategory('Shopping'),
        expenseCategory('Entertainment'),
        expenseCategory('Subscriptions'),
      ]),
      expenseCategory('Family'),
      expenseCategory('Travel'),
      incomeCategory('Income', [
        incomeCategory('Employment income'),
        incomeCategory('Business income'),
        incomeCategory('Investment income'),
      ]),
    ],
  },
]

const AGE_RANGE_OPTIONS = ['18–24', '25–34', '35–44', '45–54', '55–64', '65+'] as const

const ACCOUNT_ORDINALS = [
  'first',
  'second',
  'third',
  'fourth',
  'fifth',
  'sixth',
  'seventh',
  'eighth',
  'ninth',
  'tenth',
] as const

function accountOrdinal(accountIndex: number) {
  const accountNumber = accountIndex + 1
  if (ACCOUNT_ORDINALS[accountIndex]) return ACCOUNT_ORDINALS[accountIndex]
  let suffix = 'th'
  const lastTwoDigits = accountNumber % 100
  if (lastTwoDigits < 11 || lastTwoDigits > 13) {
    if (accountNumber % 10 === 1) suffix = 'st'
    if (accountNumber % 10 === 2) suffix = 'nd'
    if (accountNumber % 10 === 3) suffix = 'rd'
  }
  return `${accountNumber}${suffix}`
}

function initialValues(
  source: CsvOnboardingSource | undefined,
  prefill: CsvOnboardingPrefill | undefined,
  includeProfileSetup: boolean
): CsvOnboardingValues {
  return {
    source: source ?? 'manual',
    preferredName: prefill?.preferredName ?? '',
    profilePhoto: null,
    accounts: prefill?.accounts ?? [],
    reportingCurrency: prefill?.reportingCurrency ?? '',
    averageMonthlyIncome: prefill?.averageMonthlyIncome ?? '',
    averageMonthlyExpenses: prefill?.averageMonthlyExpenses ?? '',
    incomeStability: prefill?.incomeStability ?? '',
    ageBand: prefill?.ageBand ?? (includeProfileSetup ? '25–34' : ''),
    employmentStatus: prefill?.employmentStatus ?? '',
    categories: prefill?.categories ?? [],
    categoryTree: prefill?.categoryTree ?? [],
  }
}

function csvCashFlowCopy(
  prefill: CsvOnboardingPrefill | undefined,
  selectedCurrency: string
): string {
  if (
    !prefill?.cashFlowCompleteMonths ||
    !prefill.reportingCurrency ||
    selectedCurrency !== prefill.reportingCurrency
  ) {
    return 'Enter averages in your selected reporting currency.'
  }
  const monthLabel = `${prefill.cashFlowCompleteMonths} complete ${
    prefill.cashFlowCompleteMonths === 1 ? 'month' : 'months'
  }`
  if (prefill.cashFlowAvailability === 'partial' && prefill.cashFlowOmittedRows) {
    return `Calculated from ${monthLabel}; ${prefill.cashFlowOmittedRows} rows without historical FX were omitted. Update where needed.`
  }
  return `Calculated from ${monthLabel} using transaction-date FX. Update where needed.`
}

function valuesFromCsvPrefill(
  values: CsvOnboardingValues,
  prefill: CsvOnboardingPrefill | undefined
): CsvOnboardingValues {
  return {
    ...values,
    reportingCurrency: prefill?.reportingCurrency ?? values.reportingCurrency,
    averageMonthlyIncome: prefill?.averageMonthlyIncome ?? values.averageMonthlyIncome,
    averageMonthlyExpenses: prefill?.averageMonthlyExpenses ?? values.averageMonthlyExpenses,
    incomeStability: prefill?.incomeStability ?? values.incomeStability,
  }
}

function FieldLabel({ children, htmlFor }: { children: string; htmlFor?: string }) {
  return (
    <label htmlFor={htmlFor} className="onboarding-label mb-2 block text-zinc-800">
      {children}
    </label>
  )
}

const fieldClassName =
  'onboarding-detail h-10 w-full rounded-[10px] border border-zinc-200 bg-white px-3 text-zinc-950 outline-none transition-[border-color,box-shadow] placeholder:text-zinc-400 focus:border-zinc-400 focus:ring-2 focus:ring-zinc-200'

function formatGroupedAmountInput(rawValue: string): string {
  const sanitized = rawValue.replaceAll(',', '').replace(/[^\d.]/g, '')
  if (!sanitized) return ''

  const [rawInteger = '', ...fractionParts] = sanitized.split('.')
  const integer = rawInteger.replace(/^0+(?=\d)/, '') || '0'
  const groupedInteger = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  if (!sanitized.includes('.')) return groupedInteger

  return `${groupedInteger}.${fractionParts.join('').slice(0, 2)}`
}

function categoryNames(nodes: CsvImportCategoryTreeNode[]): string[] {
  return nodes.flatMap((node) => [node.name, ...categoryNames(node.children ?? [])])
}

function SelectField({
  id,
  label,
  value,
  placeholder,
  options,
  onChange,
}: {
  id: string
  label: string
  value: string
  placeholder: string
  options: readonly { value: string; label: string }[]
  onChange: (value: string) => void
}) {
  return (
    <div>
      <FieldLabel>{label}</FieldLabel>
      <VestrySelection
        id={id}
        value={value}
        ariaLabel={label}
        placeholder={placeholder}
        options={[...options]}
        onValueChange={onChange}
        triggerClassName="onboarding-detail h-10 rounded-[10px] px-3"
        contentClassName="min-w-[var(--radix-popover-trigger-width)]"
      />
    </div>
  )
}

function AgeRangeSlider({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const selectedIndex = Math.max(
    0,
    AGE_RANGE_OPTIONS.indexOf(value as (typeof AGE_RANGE_OPTIONS)[number])
  )
  return (
    <div className="onboarding-age-range">
      <div className="onboarding-age-range__heading onboarding-label">
        <label htmlFor="age-band-setup">Age</label>
        <output htmlFor="age-band-setup">{AGE_RANGE_OPTIONS[selectedIndex]}</output>
      </div>
      <AppearanceLinearSlider
        id="age-band-setup"
        label="Age"
        min={0}
        max={AGE_RANGE_OPTIONS.length - 1}
        step={1}
        value={selectedIndex}
        valueText={AGE_RANGE_OPTIONS[selectedIndex]}
        background="#FBFBFC"
        showTicks={false}
        onChange={(index) => onChange(AGE_RANGE_OPTIONS[index])}
      />
    </div>
  )
}

function StepHeading({ eyebrow, title, copy }: { eyebrow?: string; title: string; copy?: string }) {
  return (
    <div className="mb-6">
      {eyebrow ? <p className="onboarding-detail mb-1.5 text-zinc-400">{eyebrow}</p> : null}
      <h1 className="onboarding-title text-zinc-950">{title}</h1>
      {copy ? <p className="onboarding-copy mt-2 text-zinc-500">{copy}</p> : null}
    </div>
  )
}

function accountNameErrors(accounts: { name: string }[]): (string | undefined)[] {
  const names = accounts.map((account) => account.name.trim().toLowerCase())
  return names.map((name, index) => {
    if (!name) return 'Enter an account name.'
    if (names.some((other, otherIndex) => otherIndex !== index && other === name)) {
      return 'Choose a different account name.'
    }
    return undefined
  })
}

function onboardingSaveError(cause: unknown): string {
  if (
    cause instanceof UserApiError &&
    cause.body &&
    typeof cause.body === 'object' &&
    'detail' in cause.body
  ) {
    const detail = cause.body.detail
    if (typeof detail === 'string') return detail
    if (detail && typeof detail === 'object') {
      if ('validation_errors' in detail && Array.isArray(detail.validation_errors)) {
        const messages = detail.validation_errors.flatMap((error: unknown) =>
          error && typeof error === 'object' && 'msg' in error && typeof error.msg === 'string'
            ? [error.msg.replace(/^Value error, /, '')]
            : []
        )
        if (messages.length) return messages.join('. ')
      }
      if ('message' in detail && typeof detail.message === 'string') return detail.message
    }
  }
  return 'Your details could not be saved. Try again.'
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: This component owns a finite, explicit onboarding state machine whose branches map one-to-one to screens.
export function CsvOnboardingFlow({
  initialSource,
  initialStep = 'source',
  initialFile,
  includeProfileSetup = false,
  accountEmail,
  prefill: initialPrefill,
  manualAccountPrefill,
  onAnalyzeCsv,
  onConfirmCsvAccounts,
  onConfirmCsvCategories,
  onCheckpoint,
  onComplete,
  onEnterApp,
}: CsvOnboardingFlowProps) {
  const reduceMotion = useReducedMotion()
  const finishShake = useAnimationControls()
  const reviewCardRef = useRef<HTMLDivElement>(null)
  const [source, setSource] = useState<CsvOnboardingSource | undefined>(initialSource)
  const [sourceChoice, setSourceChoice] = useState<CsvOnboardingSource | undefined>(initialSource)
  const [step, setStep] = useState<CsvOnboardingStep>(initialStep)
  const [prefill, setPrefill] = useState<CsvOnboardingPrefill | undefined>(initialPrefill)
  const [file, setFile] = useState<File | null>(initialFile ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [editAccountNames, setEditAccountNames] = useState(false)
  const [manualAccountFormKey, setManualAccountFormKey] = useState(0)
  const [avatarPreviewUrl, setAvatarPreviewUrl] = useState<string | null>(null)
  const profilePhotoInputRef = useRef<HTMLInputElement>(null)
  const [values, setValues] = useState<CsvOnboardingValues>(() =>
    initialValues(initialSource, initialPrefill, includeProfileSetup)
  )
  const reportingCurrencyUnit = values.reportingCurrency || null

  const sourceSteps = source === 'csv' ? CSV_STEPS : BASE_STEPS
  const steps: CsvOnboardingStep[] = includeProfileSetup
    ? ['profile-setup', ...sourceSteps.filter((candidate) => candidate !== 'profile')]
    : sourceSteps
  const currentIndex = Math.max(0, steps.indexOf(step))
  const progress = step === 'complete' ? 100 : ((currentIndex + 1) / steps.length) * 100

  const setValue = <Key extends keyof CsvOnboardingValues>(
    key: Key,
    value: CsvOnboardingValues[Key]
  ) => setValues((current) => ({ ...current, [key]: value }))

  useEffect(
    () => () => {
      if (avatarPreviewUrl) URL.revokeObjectURL(avatarPreviewUrl)
    },
    [avatarPreviewUrl]
  )

  const goTo = async (next: CsvOnboardingStep, nextValues = values, nextPrefill = prefill) => {
    setError(null)
    try {
      await onCheckpoint?.(next, nextValues, nextPrefill)
      setStep(next)
    } catch {
      setError('Your progress could not be saved. Try again.')
    }
  }

  const goBack = async () => {
    if (currentIndex <= 0) return
    await goTo(steps[currentIndex - 1])
  }

  const goForward = async () => {
    if (currentIndex >= steps.length - 1) return
    await goTo(steps[currentIndex + 1])
  }

  const chooseSource = (nextSource: CsvOnboardingSource) => {
    setSourceChoice(nextSource)
  }

  const continueFromSource = async () => {
    if (!sourceChoice) return
    const sourceChanged = source !== undefined && source !== sourceChoice
    const nextValues: CsvOnboardingValues = {
      ...values,
      source: sourceChoice,
      ...(sourceChanged
        ? {
            accounts: [],
            categories: [],
            categoryTree: [],
            reportingCurrency: '',
            averageMonthlyIncome: '',
            averageMonthlyExpenses: '',
            incomeStability: undefined,
          }
        : {}),
    }
    setSource(sourceChoice)
    setValues(nextValues)
    await goTo(sourceChoice === 'csv' ? 'upload' : 'manual-account', nextValues)
  }

  const confirmManualAccount = async (account: CreateAccountMorphingSubmitData) => {
    const nextValues = {
      ...values,
      accounts: [...values.accounts, account],
      reportingCurrency: values.reportingCurrency || account.currencyCode,
    }
    setValues(nextValues)
    await goTo(steps[currentIndex + 1], nextValues)
  }

  const confirmManualAccountAndAddAnother = async (account: CreateAccountMorphingSubmitData) => {
    const nextValues = {
      ...values,
      accounts: [...values.accounts, account],
      reportingCurrency: values.reportingCurrency || account.currencyCode,
    }
    setBusy(true)
    setError(null)
    try {
      await onCheckpoint?.('manual-account', nextValues, prefill)
      setValues(nextValues)
      setManualAccountFormKey((current) => current + 1)
    } catch {
      setError('Your account could not be saved. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const analyzeCsv = async (event: FormEvent) => {
    event.preventDefault()
    if (!file) {
      setError('Choose a CSV file to continue.')
      return
    }

    setBusy(true)
    setError(null)
    try {
      const result = onAnalyzeCsv ? await onAnalyzeCsv(file) : { ...prefill, fileName: file.name }
      const nextValues = {
        ...values,
        reportingCurrency: result.reportingCurrency ?? values.reportingCurrency,
        averageMonthlyIncome: result.averageMonthlyIncome ?? values.averageMonthlyIncome,
        averageMonthlyExpenses: result.averageMonthlyExpenses ?? values.averageMonthlyExpenses,
        incomeStability: result.incomeStability ?? values.incomeStability,
        categories: result.categories ?? values.categories,
        categoryTree: result.categoryTree ?? values.categoryTree,
      }
      setPrefill(result)
      setValues(nextValues)
      await goTo('accounts', nextValues, result)
    } catch {
      setError('We could not read that file. Check the CSV and try again.')
    } finally {
      setBusy(false)
    }
  }

  const animateFinishError = () => {
    if (reduceMotion) return
    finishShake.stop()
    finishShake.set({ x: 0 })
    void finishShake.start({
      x: [0, -5, 5, -4, 4, -2, 2, 0],
      transition: { duration: 0.36, ease: 'easeInOut' },
    })
  }

  const finish = async () => {
    if (source === 'manual') {
      if (accountNameErrors(values.accounts).some(Boolean)) {
        setEditAccountNames(true)
        setError(null)
        animateFinishError()
        requestAnimationFrame(() => {
          reviewCardRef.current
            ?.querySelector<HTMLInputElement>('[aria-invalid="true"]')
            ?.focus({ preventScroll: true })
        })
        return
      }
    }
    setBusy(true)
    setError(null)
    try {
      if (editAccountNames) await onCheckpoint?.('review', values, prefill)
      await onComplete?.(values)
      setStep('complete')
    } catch (cause) {
      setError(onboardingSaveError(cause))
      animateFinishError()
    } finally {
      setBusy(false)
    }
  }

  const confirmCsvAccounts = async (accounts: CsvImportAccountConfirmation[]) => {
    setBusy(true)
    setError(null)
    try {
      const confirmedPrefill = await onConfirmCsvAccounts?.(accounts)
      const nextPrefill = confirmedPrefill ? { ...prefill, ...confirmedPrefill } : prefill
      const nextValues = valuesFromCsvPrefill(values, nextPrefill)
      if (confirmedPrefill) setPrefill(nextPrefill)
      setValues(nextValues)
      await goTo(steps[currentIndex + 1], nextValues, nextPrefill)
    } catch {
      setError('The account matches could not be confirmed. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const confirmCategories = async (payload: CsvOnboardingCategoryConfirmation) => {
    setBusy(true)
    setError(null)
    try {
      const confirmedPrefill =
        source === 'csv' ? await onConfirmCsvCategories?.(payload) : undefined
      const nextPrefill = confirmedPrefill ? { ...prefill, ...confirmedPrefill } : prefill
      const nextValues = valuesFromCsvPrefill(
        {
          ...values,
          categories: categoryNames(payload.tree),
          categoryTree: payload.tree,
        },
        nextPrefill
      )
      if (confirmedPrefill) setPrefill(nextPrefill)
      setValues(nextValues)
      await goTo(steps[currentIndex + 1], nextValues, nextPrefill)
    } catch {
      setError('The category setup could not be confirmed. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="onboarding-typography relative flex min-h-screen flex-col overflow-x-hidden bg-[#FBFBFC] pt-20 text-zinc-950">
      <header className="fixed inset-x-0 top-0 z-30 flex h-20 items-center justify-between gap-6 bg-[#FBFBFC] px-6 sm:px-10">
        <VestryLogo className="size-8" shape="rounded" />
        <div className="flex min-w-0 items-center gap-5">
          {step !== 'profile-setup' && step !== 'source' && step !== 'complete' ? (
            <button
              type="button"
              onClick={() => goTo('source')}
              className="onboarding-detail shrink-0 text-zinc-400 outline-none transition-colors hover:text-zinc-700 focus-visible:text-zinc-700"
            >
              Start over
            </button>
          ) : null}
          {values.preferredName.trim() || accountEmail ? (
            <p className="onboarding-detail max-w-56 truncate text-zinc-500">
              {values.preferredName.trim() || accountEmail}
            </p>
          ) : null}
        </div>
      </header>

      {step !== 'complete' ? (
        <div className="fixed top-0 left-0 z-40 h-px w-full bg-zinc-100">
          <motion.div
            className="h-full bg-zinc-950"
            animate={{ width: `${progress}%` }}
            transition={{ duration: reduceMotion ? 0 : 0.35, ease: [0.22, 1, 0.36, 1] }}
          />
        </div>
      ) : null}

      <div className="relative z-10 flex flex-1 items-center justify-center px-6 py-12 sm:py-16">
        <AnimatePresence mode="wait" initial={false}>
          <motion.section
            key={step}
            initial={reduceMotion ? false : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduceMotion ? undefined : { opacity: 0, y: -8 }}
            transition={{ duration: reduceMotion ? 0 : 0.32, ease: [0.22, 1, 0.36, 1] }}
            className={cn(
              'w-full',
              step === 'categories'
                ? 'max-w-none'
                : step === 'accounts' || step === 'complete'
                  ? 'max-w-3xl'
                  : step === 'source'
                    ? 'max-w-2xl'
                    : step === 'review'
                      ? 'max-w-xl'
                      : 'max-w-sm'
            )}
          >
            {step === 'api-keys' ? (
              <div>
                <StepHeading title="Connect your AI providers" />
                <DesktopApiKeysCard
                  appearance="onboarding"
                  onBack={includeProfileSetup ? goBack : undefined}
                  onContinue={async () => {
                    await onCheckpoint?.('source', values, prefill)
                    setError(null)
                    setStep('source')
                  }}
                />
                {error ? (
                  <p role="alert" className="onboarding-detail mt-3 text-red-600">
                    {error}
                  </p>
                ) : null}
              </div>
            ) : null}
            {step === 'profile-setup' ? (
              <form
                className="mx-auto w-full max-w-[320px]"
                onSubmit={(event) => {
                  event.preventDefault()
                  if (values.preferredName.trim() && values.employmentStatus) void goForward()
                }}
              >
                <header className="text-center">
                  <h1 className="onboarding-title text-zinc-950">Welcome to Vestry</h1>
                  <p className="onboarding-copy mt-2 text-zinc-500">
                    First things first, tell us a bit about yourself.
                  </p>
                </header>

                <div className="mt-8 flex flex-col items-center">
                  <input
                    ref={profilePhotoInputRef}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    className="sr-only"
                    aria-label="Choose profile photo"
                    onChange={(event) => {
                      const nextPhoto = event.currentTarget.files?.[0]
                      if (!nextPhoto) return
                      if (avatarPreviewUrl) URL.revokeObjectURL(avatarPreviewUrl)
                      setValue('profilePhoto', nextPhoto)
                      setAvatarPreviewUrl(URL.createObjectURL(nextPhoto))
                    }}
                  />
                  <button
                    type="button"
                    aria-label="Add a profile photo"
                    onClick={() => profilePhotoInputRef.current?.click()}
                    className="group relative flex size-24 items-center justify-center overflow-hidden rounded-full border border-zinc-200 bg-white text-2xl font-medium text-zinc-400 shadow-[0_1px_2px_rgba(0,0,0,0.05),0_8px_24px_rgba(0,0,0,0.06)] outline-none transition-shadow hover:shadow-[0_1px_2px_rgba(0,0,0,0.06),0_12px_30px_rgba(0,0,0,0.09)] focus-visible:ring-2 focus-visible:ring-zinc-300"
                  >
                    {avatarPreviewUrl ? (
                      <img
                        src={avatarPreviewUrl}
                        alt="Profile preview"
                        className="size-full object-cover"
                      />
                    ) : (
                      <span aria-hidden>
                        {values.preferredName.trim().slice(0, 1).toUpperCase() ||
                          accountEmail?.slice(0, 1).toUpperCase() ||
                          'V'}
                      </span>
                    )}
                    <HugeiconsIcon
                      icon={PencilEdit02Icon}
                      size={20}
                      strokeWidth={1.7}
                      className="absolute text-white opacity-0 drop-shadow-sm transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                      aria-hidden
                    />
                  </button>
                  <button
                    type="button"
                    onClick={() => profilePhotoInputRef.current?.click()}
                    className="onboarding-detail mt-3 text-zinc-600 transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:underline"
                  >
                    Add a photo
                  </button>
                </div>

                <div className="mt-7">
                  <FieldLabel htmlFor="preferred-name-setup">What should we call you?</FieldLabel>
                  <input
                    id="preferred-name-setup"
                    autoComplete="given-name"
                    value={values.preferredName}
                    onChange={(event) => setValue('preferredName', event.target.value)}
                    placeholder="Preferred name"
                    className={fieldClassName}
                  />
                  <div className="mt-5">
                    <AgeRangeSlider
                      value={values.ageBand}
                      onChange={(value) => setValue('ageBand', value)}
                    />
                  </div>
                  <div className="mt-4">
                    <SelectField
                      id="employment-status-setup"
                      label="Employment"
                      value={values.employmentStatus}
                      placeholder="Select employment"
                      options={[
                        { value: 'employed', label: 'Employed' },
                        { value: 'self_employed', label: 'Self-employed' },
                        { value: 'student', label: 'Student' },
                        { value: 'retired', label: 'Retired' },
                        { value: 'not_working', label: 'Not currently working' },
                      ]}
                      onChange={(value) => setValue('employmentStatus', value)}
                    />
                  </div>
                  <Button
                    type="submit"
                    disabled={!values.preferredName.trim() || !values.employmentStatus}
                    className="mt-4 w-full"
                  >
                    Continue
                  </Button>
                </div>
              </form>
            ) : null}

            {step === 'source' ? (
              <div>
                <div className="mx-auto max-w-lg text-center">
                  <StepHeading title="How would you like to start?" />
                </div>
                <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 sm:gap-7">
                  {[
                    {
                      value: 'csv' as const,
                      title: 'Upload a file',
                      description: 'Bring your existing ledger.',
                      illustration: sourceImportIllustration,
                    },
                    {
                      value: 'manual' as const,
                      title: 'Start from blank',
                      description: 'Build your ledger from the beginning.',
                      illustration: sourceBlankIllustration,
                    },
                  ].map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      onClick={() => chooseSource(option.value)}
                      aria-pressed={sourceChoice === option.value}
                      aria-labelledby={`source-${option.value}-title`}
                      aria-describedby={`source-${option.value}-description`}
                      className={cn(
                        'group flex h-full flex-col items-center rounded-[22px] border px-6 pt-6 pb-7 text-center outline-none transition-[border-color,background-color,box-shadow,transform] active:scale-[0.99] focus-visible:ring-2 focus-visible:ring-[#667587] focus-visible:ring-offset-2 sm:px-7 sm:pt-7 sm:pb-8',
                        sourceChoice === option.value
                          ? 'border-primary/35 bg-[#F8F9FA] shadow-[0_8px_24px_-12px_rgba(15,23,42,0.14),0_2px_6px_rgba(15,23,42,0.03)]'
                          : 'border-zinc-200 bg-white hover:bg-zinc-50/60'
                      )}
                    >
                      <img
                        src={option.illustration}
                        alt=""
                        width={1254}
                        height={1254}
                        draggable={false}
                        className="h-48 w-full shrink-0 object-contain select-none sm:h-52"
                      />
                      <span
                        id={`source-${option.value}-title`}
                        className="onboarding-section-title mt-6 block text-zinc-950"
                      >
                        {option.title}
                      </span>
                      <span
                        id={`source-${option.value}-description`}
                        className="onboarding-detail mt-2 block max-w-64 text-zinc-500"
                      >
                        {option.description}
                      </span>
                    </button>
                  ))}
                </div>
                <StepActions
                  onBack={includeProfileSetup ? goBack : undefined}
                  onContinue={continueFromSource}
                  continueDisabled={!sourceChoice}
                />
              </div>
            ) : null}

            {step === 'upload' ? (
              <form onSubmit={analyzeCsv}>
                <StepHeading title="Upload your file" />
                <div className="[&>div>div>button]:min-h-40 [&>div>div>button]:py-10 [&>div>div>button>svg]:mb-4 [&>div>div>button>span+span]:mt-2">
                  <CsvFileDropzone
                    file={file}
                    disabled={busy}
                    onFileChange={(nextFile) => {
                      setError(null)
                      setFile(nextFile)
                    }}
                  />
                </div>
                {error ? (
                  <p role="alert" className="onboarding-detail mt-3 text-red-600">
                    {error}
                  </p>
                ) : null}
                <div className="mt-6 flex items-center justify-between">
                  <Button type="button" variant="ghost" className="-ml-2" onClick={goBack}>
                    <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
                    Back
                  </Button>
                  <Button type="submit" disabled={busy || !file}>
                    Continue
                  </Button>
                </div>
              </form>
            ) : null}

            {step === 'accounts' ? (
              prefill?.accountImportSession ? (
                <CsvImportAccountsConfirm
                  session={prefill.accountImportSession}
                  pending={busy}
                  error={error}
                  appearance="onboarding"
                  onBack={goBack}
                  onConfirm={(accounts) => void confirmCsvAccounts(accounts)}
                />
              ) : (
                <div className="m-auto w-full max-w-sm">
                  <StepHeading
                    eyebrow="Accounts"
                    title="No accounts detected"
                    copy="Continue now and add accounts from your workspace later."
                  />
                  <StepActions onBack={goBack} onContinue={goForward} />
                </div>
              )
            ) : null}

            {step === 'manual-account' ? (
              <div className="w-full">
                <div className="mx-auto w-full max-w-[22rem]">
                  <h1 className="onboarding-title mb-1 text-zinc-950">
                    Add your {accountOrdinal(values.accounts.length)} account
                  </h1>
                </div>
                <CreateAccountMorphingFormSurface
                  key={manualAccountFormKey}
                  accounts={[]}
                  reservedAccountNames={values.accounts.map((account) => account.name)}
                  initialData={values.accounts.length === 0 ? manualAccountPrefill : undefined}
                  reportingCurrency={values.reportingCurrency || null}
                  timezone={Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'}
                  onCancel={goBack}
                  onSubmitAndAddAnother={confirmManualAccountAndAddAnother}
                  onSkip={values.accounts.length > 0 ? goForward : undefined}
                  navigationVariant="onboarding"
                  onSubmit={confirmManualAccount}
                />
              </div>
            ) : null}

            {step === 'financial-picture' ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  if (
                    values.reportingCurrency &&
                    values.averageMonthlyIncome &&
                    values.averageMonthlyExpenses &&
                    values.incomeStability
                  ) {
                    void goForward()
                  }
                }}
              >
                <StepHeading
                  title="Establish your monthly cash flow"
                  copy={
                    source === 'csv'
                      ? csvCashFlowCopy(prefill, values.reportingCurrency)
                      : undefined
                  }
                />
                <div className="grid gap-4">
                  <div>
                    <FieldLabel>Reporting currency</FieldLabel>
                    <CurrencyPicker
                      id="reporting-currency"
                      variant="settings"
                      value={values.reportingCurrency}
                      currencyCodes={CURRENCY_CODES}
                      userCurrencyCodes={prefill?.accountImportSession?.currencies ?? []}
                      ariaLabel="Reporting currency"
                      triggerClassName="onboarding-detail h-10 w-full rounded-[10px] supports-[corner-shape:squircle]:rounded-[18px] px-3"
                      contentClassName="w-[min(24rem,calc(100vw-2rem))]"
                      onValueChange={(value) => {
                        if (source !== 'csv') {
                          setValue('reportingCurrency', value)
                          return
                        }
                        if (value === prefill?.reportingCurrency) {
                          setValues((current) => valuesFromCsvPrefill(current, prefill))
                          return
                        }
                        setValues((current) => ({
                          ...current,
                          reportingCurrency: value,
                          averageMonthlyIncome: '',
                          averageMonthlyExpenses: '',
                          incomeStability: '',
                        }))
                      }}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <FieldLabel htmlFor="monthly-income">Average monthly income</FieldLabel>
                      <div className="relative">
                        {reportingCurrencyUnit ? (
                          <span className="onboarding-detail pointer-events-none absolute inset-y-0 right-3 flex items-center text-zinc-400">
                            {reportingCurrencyUnit}
                          </span>
                        ) : null}
                        <input
                          id="monthly-income"
                          inputMode="decimal"
                          value={values.averageMonthlyIncome}
                          onChange={(event) =>
                            setValue(
                              'averageMonthlyIncome',
                              formatGroupedAmountInput(event.target.value)
                            )
                          }
                          placeholder="0"
                          className={cn(fieldClassName, reportingCurrencyUnit && 'pr-14')}
                        />
                      </div>
                    </div>
                    <div>
                      <FieldLabel htmlFor="monthly-expenses">Average monthly spending</FieldLabel>
                      <div className="relative">
                        {reportingCurrencyUnit ? (
                          <span className="onboarding-detail pointer-events-none absolute inset-y-0 right-3 flex items-center text-zinc-400">
                            {reportingCurrencyUnit}
                          </span>
                        ) : null}
                        <input
                          id="monthly-expenses"
                          inputMode="decimal"
                          value={values.averageMonthlyExpenses}
                          onChange={(event) =>
                            setValue(
                              'averageMonthlyExpenses',
                              formatGroupedAmountInput(event.target.value)
                            )
                          }
                          placeholder="0"
                          className={cn(fieldClassName, reportingCurrencyUnit && 'pr-14')}
                        />
                      </div>
                    </div>
                  </div>
                  <fieldset>
                    <legend className="onboarding-label mb-2 text-zinc-800">
                      Income stability
                    </legend>
                    <div className="overflow-hidden rounded-[10px] border border-zinc-200 bg-white">
                      {[
                        { value: 'stable', label: 'Stable' },
                        { value: 'somewhat_variable', label: 'Somewhat variable' },
                        { value: 'highly_variable', label: 'Highly variable' },
                      ].map((option, index) => {
                        const selected = values.incomeStability === option.value
                        return (
                          <label
                            key={option.value}
                            className={cn(
                              'onboarding-detail flex h-10 cursor-pointer items-center justify-between px-3 text-zinc-700 transition-colors hover:bg-zinc-50',
                              index > 0 && 'border-t border-zinc-100',
                              selected && 'bg-zinc-50 text-zinc-950'
                            )}
                          >
                            {option.label}
                            <input
                              type="radio"
                              name="income-stability"
                              value={option.value}
                              checked={selected}
                              onChange={(event) => setValue('incomeStability', event.target.value)}
                              className="peer sr-only"
                            />
                            <span
                              className="flex size-4 items-center justify-center rounded-full border border-zinc-300 peer-checked:border-zinc-800"
                              aria-hidden
                            >
                              {selected ? (
                                <span className="size-2 rounded-full bg-zinc-950" />
                              ) : null}
                            </span>
                          </label>
                        )
                      })}
                    </div>
                  </fieldset>
                </div>
                <StepActions
                  onBack={goBack}
                  continueType="submit"
                  continueDisabled={
                    !values.reportingCurrency ||
                    !values.averageMonthlyIncome ||
                    !values.averageMonthlyExpenses ||
                    !values.incomeStability
                  }
                />
              </form>
            ) : null}

            {step === 'profile' ? (
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  goForward()
                }}
              >
                <StepHeading eyebrow="About you" title="A little context" />
                <div className="grid gap-4">
                  {!includeProfileSetup ? (
                    <div>
                      <FieldLabel htmlFor="preferred-name">What should we call you?</FieldLabel>
                      <input
                        id="preferred-name"
                        autoComplete="given-name"
                        value={values.preferredName}
                        onChange={(event) => setValue('preferredName', event.target.value)}
                        placeholder="Preferred name"
                        className={fieldClassName}
                      />
                    </div>
                  ) : null}
                  {!includeProfileSetup ? (
                    <SelectField
                      id="age-band"
                      label="Age range"
                      value={values.ageBand}
                      placeholder="Select age range"
                      options={AGE_RANGE_OPTIONS.map((value) => ({ value, label: value }))}
                      onChange={(value) => setValue('ageBand', value)}
                    />
                  ) : null}
                  {!includeProfileSetup ? (
                    <SelectField
                      id="employment-status"
                      label="Employment"
                      value={values.employmentStatus}
                      placeholder="Select employment"
                      options={[
                        { value: 'employed', label: 'Employed' },
                        { value: 'self_employed', label: 'Self-employed' },
                        { value: 'student', label: 'Student' },
                        { value: 'retired', label: 'Retired' },
                        { value: 'not_working', label: 'Not currently working' },
                      ]}
                      onChange={(value) => setValue('employmentStatus', value)}
                    />
                  ) : null}
                </div>
                <StepActions onBack={goBack} continueType="submit" />
              </form>
            ) : null}

            {step === 'categories' ? (
              <CsvImportCategoriesConfirm
                session={
                  prefill?.accountImportSession ?? {
                    id: 'onboarding-category-templates',
                    category_matches: [],
                  }
                }
                pending={busy}
                error={error}
                appearance="onboarding"
                strategiesOverride={ONBOARDING_CATEGORY_TEMPLATES}
                strategyContext={source === 'manual' ? 'blank' : 'csv'}
                strategyActionLabel={
                  prefill?.accountImportSession?.category_matches?.length
                    ? 'Confirm categories'
                    : 'Use template'
                }
                onBack={goBack}
                onConfirm={(payload) => void confirmCategories(payload)}
              />
            ) : null}

            {step === 'review' ? (
              <div>
                <div
                  data-testid="financial-profile-card"
                  ref={reviewCardRef}
                  className="overflow-hidden rounded-[28px] border border-zinc-200 bg-white shadow-[0_20px_60px_rgba(24,24,27,0.10)]"
                >
                  <FinancialProfileCard
                    values={values}
                    accountNameErrors={
                      editAccountNames ? accountNameErrors(values.accounts) : undefined
                    }
                    onAccountNameChange={
                      source === 'manual' && editAccountNames && !busy
                        ? (index, name) => {
                            setValues((current) => ({
                              ...current,
                              accounts: current.accounts.map((account, accountIndex) =>
                                accountIndex === index ? { ...account, name } : account
                              ),
                            }))
                          }
                        : undefined
                    }
                    accountEmail={accountEmail}
                    avatarPreviewUrl={avatarPreviewUrl}
                    csvAccountSummaries={prefill?.accountSummaries}
                    csvAccountMatches={prefill?.accountImportSession?.account_matches}
                  />
                </div>
                {source === 'manual' ? (
                  <p className="onboarding-detail mt-4 flex items-start gap-2 text-zinc-500">
                    <HugeiconsIcon
                      icon={InformationCircleIcon}
                      size={15}
                      strokeWidth={1.7}
                      className="mt-0.5 shrink-0 text-zinc-400"
                      aria-hidden
                    />
                    <span>You can add accounts after setup.</span>
                  </p>
                ) : null}
                {error ? (
                  <p role="alert" className="onboarding-detail mt-3 text-red-600">
                    {error}
                  </p>
                ) : null}
                <StepActions
                  onBack={goBack}
                  onContinue={finish}
                  continueAnimation={finishShake}
                  busy={busy}
                  continueLabel="Finish"
                />
              </div>
            ) : null}

            {step === 'complete' ? (
              <OnboardingCompletionInsights onEnter={() => onEnterApp?.()} />
            ) : null}
          </motion.section>
        </AnimatePresence>
      </div>
    </main>
  )
}

function StepActions({
  onBack,
  onContinue,
  continueType = 'button',
  continueLabel = 'Continue',
  busy = false,
  continueDisabled = false,
  continueAnimation,
}: {
  onBack?: () => void
  onContinue?: () => void
  continueType?: 'button' | 'submit'
  continueLabel?: string
  busy?: boolean
  continueDisabled?: boolean
  continueAnimation?: ReturnType<typeof useAnimationControls>
}) {
  return (
    <div className="mt-6 flex items-center justify-between">
      {onBack ? (
        <Button type="button" variant="ghost" className="-ml-2" onClick={onBack}>
          <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
          Back
        </Button>
      ) : (
        <span />
      )}
      <motion.div className="flex" animate={continueAnimation}>
        <Button
          type={continueType}
          disabled={busy || continueDisabled}
          onClick={continueType === 'button' ? onContinue : undefined}
        >
          {continueLabel}
        </Button>
      </motion.div>
    </div>
  )
}

function MetricCell({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="onboarding-detail text-zinc-400">{label}</dt>
      <dd className="mt-1 min-w-0 text-zinc-950">{value}</dd>
    </div>
  )
}

function parseReviewAmount(value: string): number {
  const parsed = Number(value.replaceAll(',', '').trim())
  return Number.isFinite(parsed) ? parsed : 0
}

function parseOptionalReviewAmount(value: string | number | null | undefined): number | undefined {
  if (value === null || value === undefined || value === '') return undefined
  const parsed = Number(typeof value === 'string' ? value.replaceAll(',', '').trim() : value)
  return Number.isFinite(parsed) ? parsed : undefined
}

function resolveReviewAccounts(
  values: CsvOnboardingValues,
  currency: string,
  csvAccountSummaries?: CsvOnboardingAccountSummary[],
  csvAccountMatches?: CsvImportSession['account_matches']
): CsvOnboardingAccountSummary[] {
  if (values.source === 'manual') {
    return values.accounts.map((account) => ({
      name: account.name,
      accountType: account.accountType,
      currencyCode: account.currencyCode,
      balance: account.openingBalance,
      creditLimit: parseOptionalReviewAmount(account.creditCard?.credit_limit),
      cardLast4: account.cardLast4,
    }))
  }
  if (csvAccountSummaries?.length) return csvAccountSummaries
  return (csvAccountMatches ?? []).map((account) => ({
    name: account.entity_name || account.source_value,
    accountType: 'asset',
    currencyCode: account.currency || currency,
  }))
}

function liabilityPressureLabel(liabilityBalance: number, utilization: number | null): string {
  if (liabilityBalance <= 0) return 'None reported'
  if (utilization === null) return 'Reported balance'
  if (utilization < 0.3) return 'Low'
  if (utilization < 0.5) return 'Elevated'
  if (utilization < 0.8) return 'High'
  return 'Critical'
}

function buildFinancialReviewMetrics(
  values: CsvOnboardingValues,
  accounts: CsvOnboardingAccountSummary[],
  currency: string
) {
  const reportingAccounts = accounts.filter((account) => account.currencyCode === currency)
  const assetBalance = reportingAccounts.reduce(
    (total, account) =>
      account.accountType === 'asset' ? total + Math.max(0, account.balance ?? 0) : total,
    0
  )
  const liabilityBalance = reportingAccounts.reduce(
    (total, account) =>
      account.accountType === 'liability' || account.accountType === 'credit_card'
        ? total + Math.abs(account.balance ?? 0)
        : total,
    0
  )
  const creditCards = reportingAccounts.filter((account) => account.accountType === 'credit_card')
  const cardBalance = creditCards.reduce(
    (total, account) => total + Math.abs(account.balance ?? 0),
    0
  )
  const creditLimit = creditCards.reduce(
    (total, account) => total + Math.max(0, account.creditLimit ?? 0),
    0
  )
  const income = parseReviewAmount(values.averageMonthlyIncome)
  const spending = parseReviewAmount(values.averageMonthlyExpenses)
  const surplus = income - spending
  const utilization = creditLimit > 0 ? cardBalance / creditLimit : null

  return {
    surplus,
    savingsRate: income > 0 ? `${((surplus / income) * 100).toFixed(1)}%` : '—',
    cashCoverage: spending > 0 ? `${(assetBalance / spending).toFixed(1)} months` : '—',
    netCash: assetBalance - liabilityBalance,
    liabilityPressure: liabilityPressureLabel(liabilityBalance, utilization),
    utilization: utilization === null ? 'Not available' : `${(utilization * 100).toFixed(1)}%`,
  }
}

export type FinancialProfileCardProps = {
  onAccountNameChange?: (index: number, name: string) => void
  accountNameErrors?: (string | undefined)[]
  values: CsvOnboardingValues
  accountEmail?: string
  avatarPreviewUrl?: string | null
  csvAccountSummaries?: CsvOnboardingAccountSummary[]
  csvAccountMatches?: CsvImportSession['account_matches']
}

export function FinancialProfileCard({
  values,
  onAccountNameChange,
  accountNameErrors = [],
  accountEmail,
  avatarPreviewUrl = null,
  csvAccountSummaries,
  csvAccountMatches,
}: FinancialProfileCardProps) {
  const accountNameErrorId = useId()
  const reduceMotion = useReducedMotion()
  const currency = values.reportingCurrency || 'HKD'
  const accounts = resolveReviewAccounts(values, currency, csvAccountSummaries, csvAccountMatches)
  const metrics = buildFinancialReviewMetrics(values, accounts, currency)
  const displayName = values.preferredName.trim() || accountEmail?.split('@')[0] || 'Your profile'

  return (
    <article className="onboarding-typography">
      <div className="p-3">
        <div
          data-testid="financial-profile-cover"
          className="relative h-52 overflow-hidden rounded-[20px]"
          style={{ backgroundImage: NEW_USER_CHECKLIST_L2_BLUE_BACKGROUND }}
        />
      </div>

      <section className="relative px-6 pt-12 pb-0 sm:px-7">
        <div
          data-testid="financial-profile-avatar"
          className="absolute -top-[52px] left-6 flex size-20 items-center justify-center overflow-hidden rounded-full border-4 border-white bg-zinc-100 text-xl font-medium text-zinc-500 sm:left-7"
        >
          {avatarPreviewUrl ? (
            <img src={avatarPreviewUrl} alt="" className="size-full object-cover" />
          ) : (
            <span aria-hidden>{displayName.slice(0, 1).toUpperCase()}</span>
          )}
        </div>

        <div data-testid="financial-profile-identity" className="flex min-w-0 flex-col gap-1.5">
          <h1 className="onboarding-title truncate text-zinc-950">{displayName}</h1>
        </div>
      </section>

      <dl
        aria-label="Financial metrics"
        className="grid grid-cols-2 gap-x-8 gap-y-6 px-6 py-6 sm:grid-cols-3 sm:px-7"
      >
        <MetricCell
          label="Monthly surplus"
          value={
            <span className="onboarding-detail text-zinc-950">
              <MoneyParts
                amount={metrics.surplus}
                currency={currency}
                options={currencyMoneyOptions(currency)}
              />
            </span>
          }
        />
        <MetricCell
          label="Savings rate"
          value={<span className="onboarding-detail tabular-nums">{metrics.savingsRate}</span>}
        />
        <MetricCell
          label="Cash coverage"
          value={<span className="onboarding-detail tabular-nums">{metrics.cashCoverage}</span>}
        />
        <MetricCell
          label="Net cash"
          value={
            <span className="onboarding-detail text-zinc-950">
              <MoneyParts
                amount={metrics.netCash}
                currency={currency}
                options={currencyMoneyOptions(currency)}
              />
            </span>
          }
        />
        <MetricCell
          label="Liability pressure"
          value={<span className="onboarding-detail">{metrics.liabilityPressure}</span>}
        />
        <MetricCell
          label="Credit utilization"
          value={<span className="onboarding-detail tabular-nums">{metrics.utilization}</span>}
        />
      </dl>

      <section className="px-6 py-6 sm:px-7" aria-labelledby="review-accounts-title">
        <div className="mb-3 flex items-center justify-between gap-4">
          <h2 id="review-accounts-title" className="onboarding-label text-zinc-900">
            Accounts
          </h2>
          <span className="onboarding-detail text-zinc-400">{accounts.length}</span>
        </div>
        <ul>
          {accounts.map((account, index) => (
            <li key={index} className="flex items-center justify-between gap-4 py-3">
              <div className="min-w-0">
                <AccountLabelWithLast4
                  last4={account.cardLast4}
                  className="onboarding-detail text-zinc-900"
                >
                  {onAccountNameChange ? (
                    <div className="flex min-w-0 w-full flex-col gap-1">
                      <input
                        aria-label={`Account ${index + 1} name`}
                        aria-invalid={Boolean(accountNameErrors[index])}
                        aria-describedby={
                          accountNameErrors[index] ? `${accountNameErrorId}-${index}` : undefined
                        }
                        className="onboarding-detail min-w-0 w-full rounded-md border border-zinc-200 px-2 py-1"
                        value={account.name}
                        onChange={(event) => onAccountNameChange(index, event.target.value)}
                      />
                      {accountNameErrors[index] ? (
                        <motion.p
                          id={`${accountNameErrorId}-${index}`}
                          role="alert"
                          className="onboarding-detail text-red-600"
                          initial={reduceMotion ? false : { opacity: 0, y: -4 }}
                          animate={{ opacity: 1, y: 0 }}
                        >
                          {accountNameErrors[index]}
                        </motion.p>
                      ) : null}
                    </div>
                  ) : (
                    <span className="truncate font-normal">{account.name}</span>
                  )}
                </AccountLabelWithLast4>
              </div>
              <span className="onboarding-detail shrink-0 whitespace-nowrap text-zinc-900 tabular-nums">
                {account.balance === undefined ? (
                  'Balance unavailable'
                ) : (
                  <MoneyParts
                    amount={account.balance}
                    currency={account.currencyCode}
                    options={currencyMoneyOptions(account.currencyCode)}
                  />
                )}
              </span>
            </li>
          ))}
          {accounts.length === 0 ? (
            <li className="onboarding-detail py-3 text-zinc-400">No accounts added</li>
          ) : null}
        </ul>
      </section>
    </article>
  )
}
