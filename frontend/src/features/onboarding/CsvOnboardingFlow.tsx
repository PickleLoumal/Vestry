import {
  Delete02Icon,
  InformationCircleIcon,
  PencilEdit02Icon,
  Upload01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import NumberFlow from '@number-flow/react'
import { AnimatePresence, motion, useAnimationControls, useReducedMotion } from 'framer-motion'
import {
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'

import deepseekLogoUrl from '@/assets/icons/deepseek-color.svg'
import typesafeLogoUrl from '@/assets/icons/typesafe-color.svg'
import { AccountCardThumbnail } from '@/components/accounts/AccountCardThumbnail'
import { AccountLabelWithLast4 } from '@/components/accounts/AccountLabelWithLast4'
import { VestryLogo } from '@/components/brand/VestryLogo'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowDown01Icon, ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { DesktopApiKeysCard } from '@/components/desktop/DesktopApiKeysCard'
import { TimezoneMapSelectDialog } from '@/components/profile/TimezoneMapSelectDialog'
import { getTimezoneDisplayParts } from '@/components/profile/timezoneDisplay'
import { SubscriptionBrandMark } from '@/components/subscriptions/SubscriptionBrandMark'
import { Button } from '@/components/ui/Button'
import { UserApiError } from '@/lib/userClient'
import { cn } from '@/lib/utils'
import {
  type CreateAccountMorphingDraft,
  CreateAccountMorphingFormSurface,
  type CreateAccountMorphingSubmitData,
  createAccountFromDraft,
  validateCreateAccountDraft,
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
import { OnboardingAccountMenu } from './OnboardingAccountMenu'
import { OnboardingCompletionInsights } from './OnboardingCompletionInsights'
import './onboarding-typography.css'

export type CsvOnboardingSource = 'csv' | 'manual'

export type CsvOnboardingStep =
  | 'profile-setup'
  | 'api-keys'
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
  timezone?: string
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
  accountDrafts?: CsvOnboardingAccountDraft[]
}

export type CsvOnboardingAccountDraft = {
  id: string
  accountIndex?: number
  form: CreateAccountMorphingDraft
}

export type CsvOnboardingAccountSummary = {
  name: string
  accountType: CreateAccountMorphingSubmitData['accountType']
  currencyCode: string
  balance?: number
  creditLimit?: number
  cardLast4?: string | null
  cardNetwork?: CreateAccountMorphingSubmitData['cardNetwork']
  cardArtId?: CreateAccountMorphingSubmitData['cardArtId']
  cardColor?: CreateAccountMorphingSubmitData['cardColor']
}

export type CsvOnboardingValues = {
  source: CsvOnboardingSource
  preferredName: string
  timezone: string
  profilePhoto: File | null
  accounts: CreateAccountMorphingSubmitData[]
  accountDrafts?: CsvOnboardingAccountDraft[]
  reportingCurrency: string
  averageMonthlyIncome: string
  averageMonthlyExpenses: string
  incomeStability: string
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
  onLogout?: () => void | Promise<void>
}

export type CsvOnboardingCategoryConfirmation = {
  source: 'csv' | 'strategy'
  strategyId: string | null
  tree: CsvImportCategoryTreeNode[]
}

const CURRENCY_CODES = currencyCodes as string[]

const STEP_NAMES: Record<CsvOnboardingStep, string> = {
  'profile-setup': 'Profile',
  'api-keys': 'AI providers',
  upload: 'Upload file',
  accounts: 'Confirm accounts',
  'manual-account': 'Add accounts',
  categories: 'Categories',
  'financial-picture': 'Cash flow',
  profile: 'Profile',
  review: 'Review',
  complete: 'Complete',
}

const BASE_STEPS: CsvOnboardingStep[] = [
  'api-keys',
  'manual-account',
  'categories',
  'financial-picture',
  'profile',
  'review',
]

const CSV_STEPS: CsvOnboardingStep[] = [
  'api-keys',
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
  prefill: CsvOnboardingPrefill | undefined
): CsvOnboardingValues {
  return {
    source: source ?? 'manual',
    preferredName: prefill?.preferredName ?? '',
    timezone: prefill?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
    profilePhoto: null,
    accounts: prefill?.accounts ?? [],
    accountDrafts: prefill?.accountDrafts ?? [],
    reportingCurrency: prefill?.reportingCurrency ?? '',
    averageMonthlyIncome: prefill?.averageMonthlyIncome ?? '',
    averageMonthlyExpenses: prefill?.averageMonthlyExpenses ?? '',
    incomeStability: prefill?.incomeStability ?? '',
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
    <label htmlFor={htmlFor} className="onboarding-label mb-2 block text-strong">
      {children}
    </label>
  )
}

const fieldClassName =
  'onboarding-detail h-10 w-full rounded-[10px] border border-border bg-background px-3 text-foreground outline-none transition-[border-color,box-shadow] placeholder:text-subtle focus:border-subtle focus:ring-2 focus:ring-border'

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

function StepHeading({ eyebrow, title, copy }: { eyebrow?: string; title: string; copy?: string }) {
  return (
    <div className="mb-6">
      {eyebrow ? <p className="onboarding-detail mb-1.5 text-subtle">{eyebrow}</p> : null}
      <h1 className="onboarding-title text-foreground">{title}</h1>
      {copy ? <p className="onboarding-copy mt-2 text-muted-foreground">{copy}</p> : null}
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
  initialSource = 'manual',
  initialStep = initialSource === 'csv' ? 'upload' : 'manual-account',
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
  onLogout,
}: CsvOnboardingFlowProps) {
  const reduceMotion = useReducedMotion()
  const finishShake = useAnimationControls()
  const reviewCardRef = useRef<HTMLDivElement>(null)
  const [step, setStep] = useState<CsvOnboardingStep>(initialStep)
  const [previewStep, setPreviewStep] = useState<CsvOnboardingStep | null>(null)
  const progressPreviewId = useId()
  const [prefill, setPrefill] = useState<CsvOnboardingPrefill | undefined>(initialPrefill)
  const [file, setFile] = useState<File | null>(initialFile ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [timezonePickerOpen, setTimezonePickerOpen] = useState(false)
  const [editAccountNames, setEditAccountNames] = useState(false)
  const [manualAccountFormKey, setManualAccountFormKey] = useState(() => crypto.randomUUID())
  const [accountEditor, setAccountEditor] = useState<{
    accountIndex?: number
    draft?: CsvOnboardingAccountDraft
  }>(() => ({
    accountIndex: initialPrefill?.accountDrafts?.[0]?.accountIndex,
    draft: initialPrefill?.accountDrafts?.[0],
  }))
  const [accountForm, setAccountForm] = useState<{
    form: CreateAccountMorphingDraft
    dirty: boolean
  } | null>(null)
  const activeDraftId = accountEditor.draft?.id ?? manualAccountFormKey
  const updateAccountForm = useCallback((form: CreateAccountMorphingDraft, dirty: boolean) => {
    setAccountForm({ form, dirty })
  }, [])
  const [avatarPreviewUrl, setAvatarPreviewUrl] = useState<string | null>(null)
  const profilePhotoInputRef = useRef<HTMLInputElement>(null)
  const [values, setValues] = useState<CsvOnboardingValues>(() =>
    initialValues(initialSource, initialPrefill)
  )
  const reportingCurrencyUnit = values.reportingCurrency || null
  const timezoneDisplay = getTimezoneDisplayParts(values.timezone)
  const cashFlowEntered =
    values.averageMonthlyIncome.trim() !== '' && values.averageMonthlyExpenses.trim() !== ''
  const cashFlowMetrics = buildFinancialMetrics(
    values,
    resolveReviewAccounts(
      values,
      values.reportingCurrency,
      prefill?.accountSummaries,
      prefill?.accountImportSession?.account_matches
    ),
    values.reportingCurrency
  )
  const cashFlowIndicators = [
    { label: 'Savings rate', value: cashFlowMetrics.savingsRate, percent: true },
    { label: 'Cash coverage', value: cashFlowMetrics.cashCoverage, percent: false },
  ]
  const source = values.source
  const accountSetupStep = source === 'csv' ? 'upload' : 'manual-account'

  const sourceSteps = source === 'csv' ? CSV_STEPS : BASE_STEPS
  const steps: CsvOnboardingStep[] = includeProfileSetup
    ? ['profile-setup', ...sourceSteps.filter((candidate) => candidate !== 'profile')]
    : sourceSteps
  const currentIndex = Math.max(0, steps.indexOf(step))
  const previewHasContent = [
    'profile-setup',
    'profile',
    'api-keys',
    'manual-account',
    'accounts',
    'categories',
    'financial-picture',
  ].includes(previewStep ?? '')
  const categoryTemplate = ONBOARDING_CATEGORY_TEMPLATES.find((template) => {
    const names = categoryNames(template.tree)
    return (
      names.length === values.categories.length &&
      names.every((name, index) => name === values.categories[index])
    )
  })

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
    if (busy) return
    setError(null)
    setBusy(true)
    try {
      const checkpointValues =
        step === 'manual-account' ? retainAccountDraft(nextValues) : nextValues
      await onCheckpoint?.(next, checkpointValues, nextPrefill)
      setValues(checkpointValues)
      if (step === 'manual-account') {
        openAccountEditor({
          accountIndex:
            accountEditor.accountIndex ??
            (checkpointValues.accounts.length > nextValues.accounts.length
              ? checkpointValues.accounts.length - 1
              : undefined),
          draft: checkpointValues.accountDrafts?.find((entry) => entry.id === activeDraftId),
        })
      }
      setStep(next)
    } catch {
      setError('Your progress could not be saved. Try again.')
    } finally {
      setBusy(false)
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

  const openAccountEditor = (editor: typeof accountEditor) => {
    setAccountForm(null)
    setAccountEditor(editor)
    setManualAccountFormKey(crypto.randomUUID())
  }

  const retainAccountDraft = (nextValues: CsvOnboardingValues): CsvOnboardingValues => {
    const current = accountForm
    if (!current || (!current.dirty && !accountEditor.draft)) {
      return nextValues
    }
    const remainingDrafts = (nextValues.accountDrafts ?? []).filter(
      (entry) =>
        entry.id !== activeDraftId &&
        (accountEditor.accountIndex === undefined ||
          entry.accountIndex !== accountEditor.accountIndex)
    )
    const reservedNames = [
      ...nextValues.accounts.filter((_, index) => index !== accountEditor.accountIndex),
      ...remainingDrafts.map((entry) => entry.form),
    ].map((account) => account.name)
    if (Object.keys(validateCreateAccountDraft(current.form, reservedNames)).length === 0) {
      const saved =
        accountEditor.accountIndex === undefined
          ? undefined
          : nextValues.accounts[accountEditor.accountIndex]
      const account = createAccountFromDraft(
        current.form,
        nextValues.timezone,
        saved
      )
      return {
        ...nextValues,
        accounts:
          accountEditor.accountIndex === undefined
            ? [...nextValues.accounts, account]
            : nextValues.accounts.map((entry, index) =>
                index === accountEditor.accountIndex ? { ...entry, ...account } : entry
              ),
        accountDrafts: remainingDrafts,
        reportingCurrency: nextValues.reportingCurrency || account.currencyCode,
      }
    }
    const draft: CsvOnboardingAccountDraft = {
      id: activeDraftId,
      accountIndex: accountEditor.accountIndex,
      form: current.form,
    }
    return {
      ...nextValues,
      accountDrafts: [...remainingDrafts, draft],
    }
  }

  const saveAccountEditor = async (
    nextValues: CsvOnboardingValues,
    editor: typeof accountEditor,
    nextStep: CsvOnboardingStep = 'manual-account',
    resetForm = true
  ) => {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await onCheckpoint?.(nextStep, nextValues, prefill)
      setValues(nextValues)
      if (resetForm) openAccountEditor(editor)
      else setAccountEditor(editor)
      setStep(nextStep)
    } catch {
      setError('Your progress could not be saved. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const switchAccount = (editor: typeof accountEditor) =>
    saveAccountEditor(retainAccountDraft(values), editor)

  const deleteAccount = (target: typeof accountEditor) => {
    const active =
      target.accountIndex !== undefined
        ? target.accountIndex === accountEditor.accountIndex
        : target.draft?.id === activeDraftId
    const retained = active ? values : retainAccountDraft(values)
    const deletedIndex = target.accountIndex
    const nextValues: CsvOnboardingValues = {
      ...retained,
      accounts: retained.accounts.filter((_, index) => index !== deletedIndex),
      accountDrafts: (retained.accountDrafts ?? [])
        .filter((entry) =>
          deletedIndex !== undefined
            ? entry.accountIndex !== deletedIndex
            : entry.id !== target.draft?.id
        )
        .map((entry) =>
          deletedIndex !== undefined &&
          entry.accountIndex !== undefined &&
          entry.accountIndex > deletedIndex
            ? { ...entry, accountIndex: entry.accountIndex - 1 }
            : entry
        ),
    }
    const retainedIndex =
      accountEditor.accountIndex ??
      (retained.accounts.length > values.accounts.length ? retained.accounts.length - 1 : undefined)
    const accountIndex =
      deletedIndex !== undefined && retainedIndex !== undefined && retainedIndex > deletedIndex
        ? retainedIndex - 1
        : retainedIndex
    const draft = nextValues.accountDrafts?.find((entry) =>
      accountIndex !== undefined ? entry.accountIndex === accountIndex : entry.id === activeDraftId
    )
    return saveAccountEditor(
      nextValues,
      active ? {} : { accountIndex, draft },
      'manual-account',
      active
    )
  }

  const confirmManualAccount = async (
    account: CreateAccountMorphingSubmitData,
    addAnother = false
  ) => {
    const nextValues: CsvOnboardingValues = {
      ...values,
      accounts:
        accountEditor.accountIndex === undefined
          ? [...values.accounts, account]
          : values.accounts.map((saved, index) =>
              index === accountEditor.accountIndex ? { ...saved, ...account } : saved
            ),
      accountDrafts: (values.accountDrafts ?? []).filter(
        (entry) =>
          entry.id !== accountEditor.draft?.id &&
          (accountEditor.accountIndex === undefined ||
            entry.accountIndex !== accountEditor.accountIndex)
      ),
      reportingCurrency: values.reportingCurrency || account.currencyCode,
    }
    await saveAccountEditor(nextValues, {}, addAnother ? 'manual-account' : steps[currentIndex + 1])
  }

  const skipManualAccount = async () => {
    const nextValues = {
      ...values,
      accountDrafts: (values.accountDrafts ?? []).filter(
        (entry) =>
          entry.id !== accountEditor.draft?.id &&
          (accountEditor.accountIndex === undefined ||
            entry.accountIndex !== accountEditor.accountIndex)
      ),
    }
    await saveAccountEditor(nextValues, {}, steps[currentIndex + 1])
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
      const nextValues = {
        ...values,
        categories: categoryNames(payload.tree),
        categoryTree: payload.tree,
      }
      if (confirmedPrefill) setPrefill(nextPrefill)
      setValues(nextValues)
      await goTo(steps[currentIndex + 1], nextValues, nextPrefill)
    } catch {
      setError('The category setup could not be confirmed. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const accountCards = [
    ...values.accounts.map((account, accountIndex) => ({
      accountIndex,
      account,
      draft: values.accountDrafts?.find((entry) => entry.accountIndex === accountIndex),
    })),
    ...(values.accountDrafts ?? [])
      .filter((entry) => entry.accountIndex === undefined)
      .map((draft) => ({
        accountIndex: undefined,
        account: undefined,
        draft,
      })),
  ]
  if (
    accountCards.length > 0 &&
    accountEditor.accountIndex === undefined &&
    !accountEditor.draft &&
    accountForm?.dirty
  ) {
    accountCards.push({
      accountIndex: undefined,
      account: undefined,
      draft: { id: activeDraftId, form: accountForm.form },
    })
  }
  const sidebarAccounts = accountCards.filter((entry) =>
    entry.accountIndex !== undefined
      ? entry.accountIndex !== accountEditor.accountIndex
      : entry.draft?.id !== activeDraftId
  )
  const showNewAccountCard =
    accountEditor.accountIndex !== undefined || Boolean(accountEditor.draft) || accountForm?.dirty

  return (
    <main className="onboarding-typography relative flex min-h-screen flex-col overflow-x-hidden bg-[#FBFBFC] pt-20 text-zinc-950">
      <header className="electron-drag-region fixed inset-x-0 top-0 z-30 grid h-20 grid-cols-[1fr_minmax(0,24rem)_1fr] items-center gap-6 bg-[#FBFBFC] px-6 sm:px-10">
        <VestryLogo className="electron-no-drag size-8 shrink-0" shape="rounded" />
        {step !== 'complete' ? (
          <nav aria-label="Setup progress" className="electron-no-drag flex w-full max-w-sm min-w-0 gap-1.5">
            {steps.map((candidate, index) => (
              <div
                key={candidate}
                className="relative min-w-0 flex-1"
                onMouseEnter={() => setPreviewStep(candidate)}
                onMouseLeave={() =>
                  setPreviewStep((current) => (current === candidate ? null : current))
                }
              >
                <button
                  type="button"
                  aria-label={`Go to step ${index + 1}: ${STEP_NAMES[candidate]}`}
                  aria-current={candidate === step ? 'step' : undefined}
                  aria-describedby={
                    previewStep === candidate && previewHasContent ? progressPreviewId : undefined
                  }
                  disabled={busy}
                  onClick={() => void goTo(candidate)}
                  onFocus={() => setPreviewStep(candidate)}
                  onBlur={() =>
                    setPreviewStep((current) => (current === candidate ? null : current))
                  }
                  className="group flex h-10 w-full items-center rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-[#557CBE] focus-visible:ring-offset-2"
                >
                  <span
                    className={cn(
                      'h-1 w-full rounded-full transition-opacity group-hover:opacity-60',
                      index < currentIndex
                        ? 'bg-inverse'
                        : index === currentIndex
                          ? 'bg-[#557CBE]'
                          : 'bg-surface-pressed'
                    )}
                  />
                </button>
                {previewStep === candidate && previewHasContent ? (
                  <div className="absolute top-full left-1/2 z-10 w-max -translate-x-1/2">
                    <motion.div
                      id={progressPreviewId}
                      initial={reduceMotion ? false : { opacity: 0, y: -4 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: reduceMotion ? 0 : 0.18 }}
                      className="flex flex-col items-center gap-3 pb-3 text-center text-xs text-muted-foreground"
                    >
                      {candidate === 'profile-setup' || candidate === 'profile' ? (
                        <div className="flex max-w-56 items-center gap-2">
                          <span className="onboarding-progress-avatar flex size-5 shrink-0 items-center justify-center">
                            {avatarPreviewUrl ? (
                              <img
                                src={avatarPreviewUrl}
                                alt=""
                                className="size-full rounded-full object-cover"
                              />
                            ) : (
                              <span aria-hidden className="onboarding-avatar-monogram">
                                {values.preferredName.trim().slice(0, 1).toUpperCase() ||
                                  accountEmail?.slice(0, 1).toUpperCase() ||
                                  'V'}
                              </span>
                            )}
                          </span>
                          <span className="truncate font-semibold text-strong">
                            {values.preferredName.trim() || 'Your profile'}
                          </span>
                        </div>
                      ) : null}
                      {candidate === 'api-keys' ? (
                        <div
                          role="img"
                          aria-label="TypeSafe and DeepSeek"
                          className="onboarding-provider-fan onboarding-provider-fan--preview"
                        >
                          <SubscriptionBrandMark
                            name="TypeSafe"
                            iconUrl={typesafeLogoUrl}
                            className="onboarding-provider-tile onboarding-provider-tile--typesafe"
                          />
                          <SubscriptionBrandMark
                            name="DeepSeek"
                            iconUrl={deepseekLogoUrl}
                            className="onboarding-provider-tile onboarding-provider-tile--deepseek"
                          />
                        </div>
                      ) : null}
                      {candidate === 'manual-account' || candidate === 'accounts' ? (
                        values.accounts.length ? (
                          <div className="flex max-w-[min(40rem,calc(100vw-3rem))] gap-3 overflow-x-auto px-2 pt-1 pb-3">
                            {values.accounts.map((account, accountIndex) => (
                              <motion.div
                                key={account.name}
                                initial={
                                  reduceMotion ? false : { opacity: 0, x: -accountIndex * 18, y: 4 }
                                }
                                animate={{ opacity: 1, x: 0, y: 0 }}
                                transition={{
                                  duration: reduceMotion ? 0 : 0.28,
                                  delay: reduceMotion ? 0 : Math.min(accountIndex * 0.04, 0.2),
                                  ease: [0.22, 1, 0.36, 1],
                                }}
                                className="flex w-[72px] shrink-0 flex-col items-center gap-2"
                              >
                                <AccountCardThumbnail
                                  account={{
                                    id: `onboarding-account-${accountIndex}`,
                                    name: account.name,
                                    card_network: account.cardNetwork,
                                  }}
                                  width={72}
                                  artId={account.cardArtId ?? null}
                                  color={account.cardColor ?? 'blue'}
                                />
                                <span className="w-full truncate">{account.name}</span>
                              </motion.div>
                            ))}
                          </div>
                        ) : (
                          <p>No accounts added</p>
                        )
                      ) : null}
                      {candidate === 'categories' ? (
                        <p className="flex items-center gap-2 whitespace-nowrap text-secondary-text">
                          <span
                            aria-hidden
                            className="size-1.5 shrink-0 rounded-full bg-[#557CBE]"
                          />
                          {categoryTemplate?.name ??
                            (values.categories.length
                              ? source === 'csv'
                                ? 'Imported categories'
                                : 'Custom categories'
                              : 'No template selected')}
                        </p>
                      ) : null}
                      {candidate === 'financial-picture' ? (
                        <dl className="grid gap-1.5 text-left text-xs leading-4">
                          {cashFlowIndicators.map(({ label, value, percent }) => (
                            <div key={label} className="flex items-baseline justify-between gap-4">
                              <dt>{label}</dt>
                              <dd
                                className={cn(
                                  'whitespace-nowrap font-medium tabular-nums',
                                  percent ? 'text-[#315990]' : 'text-[#357953]'
                                )}
                              >
                                {cashFlowEntered && value !== null
                                  ? `${(percent ? value * 100 : value).toFixed(1)}${percent ? '%' : ' months'}`
                                  : '—'}
                              </dd>
                            </div>
                          ))}
                        </dl>
                      ) : null}
                    </motion.div>
                  </div>
                ) : null}
              </div>
            ))}
          </nav>
        ) : null}
        <div className="col-start-3 flex min-w-0 items-center justify-end gap-5">
          {accountEmail && onLogout ? (
            <OnboardingAccountMenu email={accountEmail} onLogout={onLogout} />
          ) : values.preferredName.trim() || accountEmail ? (
            <p className="electron-no-drag onboarding-detail max-w-56 truncate text-muted-foreground">
              {values.preferredName.trim() || accountEmail}
            </p>
          ) : null}
        </div>
      </header>

      <div className="relative z-10 flex flex-1 items-center justify-center px-6 py-12 sm:py-16">
        <AnimatePresence initial={false}>
          {step === 'manual-account' && accountCards.length > 0 ? (
            <motion.aside
              key="account-sidebar"
              initial={reduceMotion ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: reduceMotion ? 0 : 0.2 }}
              aria-label="Added accounts"
              className="absolute top-12 left-1/2 flex h-44 w-[calc(100%-3rem)] max-w-sm -translate-x-1/2 flex-col sm:top-16 lg:fixed lg:top-[calc(50dvh+2.5rem)] lg:right-[calc(50%+14.5rem)] lg:left-auto lg:h-[min(36rem,calc(100dvh-12rem))] lg:w-64 lg:max-w-none lg:translate-x-0 lg:-translate-y-1/2 xl:right-[calc(50%+18rem)] xl:w-80 2xl:right-[calc(50%+20rem)]"
            >
              <div className="mb-5 flex shrink-0 items-center justify-between gap-4 text-muted-foreground">
                <h2 className="onboarding-copy">Added accounts</h2>
                <span aria-label="Account count" className="onboarding-detail tabular-nums">
                  {accountCards.length}
                </span>
              </div>
              {/* Keep floating actions and card shadows inside the scrollable area. */}
              <ul
                aria-label="Added accounts"
                className="-my-4 -ml-12 -mr-5 flex min-h-0 flex-1 gap-6 overflow-x-auto py-4 pl-12 pr-5 lg:flex-col lg:overflow-x-hidden lg:overflow-y-auto"
              >
                <AnimatePresence initial={false} mode="popLayout">
                  {accountCards.map((entry) => {
                    const active =
                      entry.accountIndex !== undefined
                        ? entry.accountIndex === accountEditor.accountIndex
                        : entry.draft?.id === activeDraftId
                    const account =
                      (active ? accountForm?.form : undefined) ??
                      entry.draft?.form ??
                      entry.account!
                    const name = account.name.trim() || 'Untitled account'
                    return (
                      <motion.li
                        key={
                          entry.accountIndex === undefined
                            ? entry.draft?.id
                            : `account-${entry.account?.name}`
                        }
                        layout={reduceMotion ? false : 'position'}
                        initial={reduceMotion ? false : { opacity: 0, x: -8 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0, x: -8 }}
                        transition={{
                          duration: reduceMotion ? 0 : 0.22,
                          ease: [0.22, 1, 0.36, 1],
                        }}
                        className="group/account relative shrink-0 py-1"
                      >
                        <div className="pointer-events-none absolute inset-y-0 right-full flex flex-col justify-center gap-1 pr-2 opacity-0 transition-opacity group-hover/account:pointer-events-auto group-hover/account:opacity-100 group-focus-within/account:pointer-events-auto group-focus-within/account:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100">
                          <button
                            type="button"
                            aria-label={`Edit fields for ${name}`}
                            title="Edit"
                            disabled={busy || active}
                            onClick={() =>
                              void switchAccount({
                                accountIndex: entry.accountIndex,
                                draft: entry.draft,
                              })
                            }
                            className="flex size-7 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-[#557CBE] disabled:cursor-default disabled:opacity-40"
                          >
                            <HugeiconsIcon
                              icon={PencilEdit02Icon}
                              size={16}
                              strokeWidth={1.7}
                              aria-hidden
                            />
                          </button>
                          <button
                            type="button"
                            aria-label={`Delete ${name}`}
                            title="Delete"
                            disabled={busy}
                            onClick={() =>
                              void deleteAccount({
                                accountIndex: entry.accountIndex,
                                draft: entry.draft,
                              })
                            }
                            className="flex size-7 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-red-ink focus-visible:ring-2 focus-visible:ring-[#557CBE] disabled:cursor-default disabled:opacity-40"
                          >
                            <HugeiconsIcon
                              icon={Delete02Icon}
                              size={16}
                              strokeWidth={1.7}
                              aria-hidden
                            />
                          </button>
                        </div>
                        <button
                          type="button"
                          aria-label={`Edit ${name}`}
                          aria-current={active ? 'true' : undefined}
                          disabled={busy || active}
                          onClick={() =>
                            void switchAccount({
                              accountIndex: entry.accountIndex,
                              draft: entry.draft,
                            })
                          }
                          className="flex w-full items-center gap-4 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-[#557CBE] disabled:cursor-default"
                        >
                          <span
                            className={cn(
                              'relative shrink-0 [&>span:first-child]:transition-[opacity,filter] [&>span:first-child]:duration-200 motion-reduce:[&>span:first-child]:transition-none',
                              entry.draft &&
                                !active &&
                                '[&>span:first-child]:opacity-40 [&>span:first-child]:grayscale'
                            )}
                          >
                            <AccountCardThumbnail
                              account={{
                                id: entry.draft?.id ?? `onboarding-account-${entry.accountIndex}`,
                                name,
                                card_network: account.cardNetwork,
                              }}
                              width={112}
                              artId={account.cardArtId ?? null}
                              color={account.cardColor ?? 'blue'}
                            />
                            <AnimatePresence initial={false}>
                              {entry.draft || active ? (
                                <motion.span
                                  aria-hidden
                                  initial={{ opacity: 0 }}
                                  animate={{ opacity: 1 }}
                                  exit={{ opacity: 0 }}
                                  transition={{ duration: reduceMotion ? 0 : 0.2 }}
                                  className="pointer-events-none absolute -inset-1 rounded-lg border border-dashed border-border-strong"
                                />
                              ) : null}
                            </AnimatePresence>
                          </span>
                          <span className="min-w-0">
                            <span className="onboarding-section-title block break-words text-foreground">
                              {name}
                            </span>
                            <motion.span
                              key={active ? 'editing' : entry.draft ? 'drafted' : 'saved'}
                              initial={reduceMotion ? false : { opacity: 0 }}
                              animate={{ opacity: 1 }}
                              transition={{ duration: reduceMotion ? 0 : 0.2 }}
                              className="onboarding-detail mt-1 block text-muted-foreground"
                            >
                              {active ? (
                                'Editing'
                              ) : entry.draft ? (
                                'Drafted'
                              ) : (
                                <MoneyParts
                                  amount={entry.account?.openingBalance ?? 0}
                                  currency={account.currencyCode}
                                  options={currencyMoneyOptions(account.currencyCode)}
                                />
                              )}
                            </motion.span>
                          </span>
                        </button>
                      </motion.li>
                    )
                  })}
                  {showNewAccountCard ? (
                    <motion.li
                      key="new-account"
                      layout={reduceMotion ? false : 'position'}
                      initial={reduceMotion ? false : { opacity: 0, x: -8 }}
                      animate={{ opacity: 1, x: 0 }}
                      exit={{ opacity: 0, x: -8 }}
                      transition={{
                        duration: reduceMotion ? 0 : 0.22,
                        ease: [0.22, 1, 0.36, 1],
                      }}
                      className="shrink-0 py-1"
                    >
                      <button
                        type="button"
                        aria-label="New account"
                        className="flex w-full items-center gap-4 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-[#557CBE] disabled:cursor-wait"
                        disabled={busy}
                        onClick={() => void switchAccount({})}
                      >
                        <span className="relative shrink-0 [&>span:first-child]:opacity-30 [&>span:first-child]:grayscale">
                          <AccountCardThumbnail
                            account={{
                              id: 'onboarding-new-account',
                              name: 'New account',
                              card_network: 'generic',
                            }}
                            width={112}
                            artId={null}
                            color="blue"
                          />
                          <span
                            aria-hidden
                            className="pointer-events-none absolute -inset-1 rounded-lg border border-dashed border-border-strong"
                          />
                        </span>
                        <span className="onboarding-section-title text-muted-foreground">New account</span>
                      </button>
                    </motion.li>
                  ) : null}
                </AnimatePresence>
              </ul>
            </motion.aside>
          ) : null}
        </AnimatePresence>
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
                  : step === 'review'
                    ? 'max-w-xl'
                    : 'max-w-sm'
            )}
          >
            {step === 'api-keys' ? (
              <div>
                <div aria-hidden className="onboarding-provider-fan">
                  <SubscriptionBrandMark
                    name="TypeSafe"
                    iconUrl={typesafeLogoUrl}
                    size="lg"
                    className="onboarding-provider-tile onboarding-provider-tile--typesafe"
                  />
                  <SubscriptionBrandMark
                    name="DeepSeek"
                    iconUrl={deepseekLogoUrl}
                    size="lg"
                    className="onboarding-provider-tile onboarding-provider-tile--deepseek"
                  />
                </div>
                <StepHeading title="Connect your AI providers" />
                <DesktopApiKeysCard
                  appearance="onboarding"
                  onBack={includeProfileSetup ? goBack : undefined}
                  onContinue={goForward}
                />
                {error ? (
                  <p role="alert" className="onboarding-detail mt-3 text-red-ink">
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
                  if (values.preferredName.trim()) void goForward()
                }}
              >
                <header className="text-center">
                  <h1 className="onboarding-title text-foreground">Welcome to Vestry</h1>
                  <p className="onboarding-copy mt-2 text-muted-foreground">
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
                    className={cn(
                      'relative flex size-24 items-center justify-center overflow-hidden rounded-full border border-zinc-200/80 bg-white shadow-[0_2px_8px_rgba(0,0,0,0.04)] outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
                      !avatarPreviewUrl && 'onboarding-avatar-placeholder'
                    )}
                  >
                    {avatarPreviewUrl ? (
                      <img
                        src={avatarPreviewUrl}
                        alt="Profile preview"
                        className="size-full object-cover"
                      />
                    ) : (
                      <span aria-hidden className="onboarding-avatar-monogram">
                        {values.preferredName.trim().slice(0, 1).toUpperCase() ||
                          accountEmail?.slice(0, 1).toUpperCase() ||
                          'V'}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => profilePhotoInputRef.current?.click()}
                    className="onboarding-detail mt-4 inline-flex items-center gap-1.5 text-secondary-text transition-colors hover:text-foreground focus-visible:outline-none focus-visible:underline"
                  >
                    <HugeiconsIcon icon={Upload01Icon} size={16} strokeWidth={1.7} aria-hidden />
                    Upload your own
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
                    <FieldLabel htmlFor="onboarding-timezone">Timezone</FieldLabel>
                    <button
                      type="button"
                      id="onboarding-timezone"
                      aria-haspopup="dialog"
                      disabled={busy}
                      onClick={() => setTimezonePickerOpen(true)}
                      className={cn(fieldClassName, 'flex items-center justify-between gap-2 text-left')}
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <span className="shrink-0 tabular-nums text-subtle">
                          {timezoneDisplay.offset}
                        </span>
                        <span className="truncate">{timezoneDisplay.location}</span>
                      </span>
                      <HugeiconsIcon
                        icon={ArrowDown01Icon}
                        size={15}
                        strokeWidth={1.7}
                        className="shrink-0 text-subtle"
                        aria-hidden
                      />
                    </button>
                  </div>
                  {error ? (
                    <p role="alert" className="onboarding-detail mt-3 text-red-ink">
                      {error}
                    </p>
                  ) : null}
                  <div className="mt-8 flex justify-end">
                    <Button type="submit" disabled={busy || !values.preferredName.trim()}>
                      Continue
                    </Button>
                  </div>
                </div>
              </form>
            ) : null}

            <TimezoneMapSelectDialog
              open={timezonePickerOpen}
              value={values.timezone}
              onOpenChange={setTimezonePickerOpen}
              onValueChange={(timezone) => setValue('timezone', timezone)}
            />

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
                  <p role="alert" className="onboarding-detail mt-3 text-red-ink">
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
              <div className={cn('relative w-full', accountCards.length > 0 && 'pt-52 lg:pt-0')}>
                <div className="mx-auto w-full max-w-[22rem]">
                  <h1 className="onboarding-title mb-1 text-foreground">
                    {accountEditor.accountIndex !== undefined || accountEditor.draft
                      ? 'Edit account'
                      : `Add your ${accountOrdinal(sidebarAccounts.length)} account`}
                  </h1>
                </div>
                <fieldset disabled={busy} className="min-w-0">
                  <CreateAccountMorphingFormSurface
                    key={manualAccountFormKey}
                    accounts={[]}
                    reservedAccountNames={sidebarAccounts.map(
                      (entry) => (entry.draft?.form ?? entry.account!).name
                    )}
                    initialData={
                      accountEditor.accountIndex !== undefined
                        ? values.accounts[accountEditor.accountIndex]
                        : values.accounts.length === 0
                          ? manualAccountPrefill
                          : undefined
                    }
                    initialDraft={accountEditor.draft?.form}
                    onDraftChange={updateAccountForm}
                    reportingCurrency={values.reportingCurrency || null}
                    timezone={values.timezone}
                    onCancel={goBack}
                    onSubmitAndAddAnother={(account) => confirmManualAccount(account, true)}
                    onSkip={values.accounts.length > 0 ? skipManualAccount : undefined}
                    navigationVariant="onboarding"
                    onSubmit={confirmManualAccount}
                  />
                </fieldset>
                {error ? (
                  <p role="alert" className="onboarding-detail mt-3 text-red-ink">
                    {error}
                  </p>
                ) : null}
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
                <motion.div
                  initial={false}
                  animate={{ opacity: cashFlowEntered ? 1 : 0 }}
                  transition={{ duration: reduceMotion ? 0 : 0.2 }}
                  aria-hidden={!cashFlowEntered}
                  className="mb-6 flex flex-col items-start gap-4"
                >
                  {cashFlowIndicators.map(({ label, value, percent }) => (
                    <div key={label} className="flex min-w-0 flex-col items-start gap-1">
                      <span className="onboarding-detail text-muted-foreground">{label}</span>
                      <output
                        aria-label={`${label}: ${value === null ? 'unavailable' : `${(percent ? value * 100 : value).toFixed(1)}${percent ? '%' : ' months'}`}`}
                        aria-live="off"
                        className={cn(
                          'onboarding-cash-flow-value text-4xl font-medium tracking-tight tabular-nums',
                          !percent && 'onboarding-cash-flow-value--coverage'
                        )}
                      >
                        {cashFlowEntered && value === null ? (
                          '—'
                        ) : (
                          <NumberFlow
                            value={value ?? 0}
                            locales="en-HK"
                            format={{
                              style: percent ? 'percent' : 'decimal',
                              minimumFractionDigits: 1,
                              maximumFractionDigits: 1,
                            }}
                            suffix={percent ? undefined : ' months'}
                            animated={!reduceMotion}
                            transformTiming={{
                              duration: 450,
                              easing: 'cubic-bezier(0.2, 0, 0, 1)',
                            }}
                            className="[font-weight:inherit] [letter-spacing:inherit] [&::part(fraction)]:text-[0.6em] [&::part(suffix)]:text-[0.6em]"
                          />
                        )}
                      </output>
                    </div>
                  ))}
                </motion.div>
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
                          <span className="onboarding-detail pointer-events-none absolute inset-y-0 right-3 flex items-center text-subtle">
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
                          <span className="onboarding-detail pointer-events-none absolute inset-y-0 right-3 flex items-center text-subtle">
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
                    <legend className="onboarding-label mb-2 text-strong">
                      Income stability
                    </legend>
                    <div className="overflow-hidden rounded-[10px] border border-border bg-background">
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
                              'onboarding-detail flex h-10 cursor-pointer items-center justify-between px-3 text-strong transition-colors hover:bg-surface-soft',
                              index > 0 && 'border-t border-border-soft',
                              selected && 'bg-surface-soft text-foreground'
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
                              className="flex size-4 items-center justify-center rounded-full border border-border-strong peer-checked:border-strong"
                              aria-hidden
                            >
                              {selected ? (
                                <span className="size-2 rounded-full bg-inverse" />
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
                initialStrategy={categoryTemplate}
                onStrategySelect={(strategy) =>
                  setValues((current) => ({
                    ...current,
                    categories: categoryNames(strategy.tree),
                    categoryTree: strategy.tree,
                  }))
                }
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
                  <p className="onboarding-detail mt-4 flex items-start gap-2 text-muted-foreground">
                    <HugeiconsIcon
                      icon={InformationCircleIcon}
                      size={15}
                      strokeWidth={1.7}
                      className="mt-0.5 shrink-0 text-subtle"
                      aria-hidden
                    />
                    <span>You can add accounts after setup.</span>
                  </p>
                ) : null}
                {error ? (
                  <p role="alert" className="onboarding-detail mt-3 text-red-ink">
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
          aria-busy={busy}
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
      <dt className="onboarding-detail text-subtle">{label}</dt>
      <dd className="mt-1 min-w-0 text-foreground">{value}</dd>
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

function monthlySavingsRate(
  values: Pick<CsvOnboardingValues, 'averageMonthlyIncome' | 'averageMonthlyExpenses'>
): number | null {
  const income = parseOptionalReviewAmount(values.averageMonthlyIncome)
  const spending = parseOptionalReviewAmount(values.averageMonthlyExpenses)
  if (income === undefined || income <= 0 || spending === undefined) return null
  return (income - spending) / income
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
      cardNetwork: account.cardNetwork,
      cardArtId: account.cardArtId,
      cardColor: account.cardColor,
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

function buildFinancialMetrics(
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
  const savingsRate = monthlySavingsRate(values)
  const utilization = creditLimit > 0 ? cardBalance / creditLimit : null

  return {
    surplus,
    savingsRate,
    cashCoverage: spending > 0 ? assetBalance / spending : null,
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
  const metrics = buildFinancialMetrics(values, accounts, currency)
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
          className="absolute -top-[52px] left-6 flex size-20 items-center justify-center overflow-hidden rounded-full border-4 border-background bg-muted text-xl font-medium text-muted-foreground sm:left-7"
        >
          {avatarPreviewUrl ? (
            <img src={avatarPreviewUrl} alt="" className="size-full object-cover" />
          ) : (
            <span aria-hidden>{displayName.slice(0, 1).toUpperCase()}</span>
          )}
        </div>

        <div data-testid="financial-profile-identity" className="flex min-w-0 flex-col gap-1.5">
          <h1 className="onboarding-title truncate text-foreground">{displayName}</h1>
        </div>
      </section>

      <dl
        aria-label="Financial metrics"
        className="grid grid-cols-2 gap-x-8 gap-y-6 px-6 py-6 sm:grid-cols-3 sm:px-7"
      >
        <MetricCell
          label="Monthly surplus"
          value={
            <span className="onboarding-detail text-foreground">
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
          value={
            <span className="onboarding-detail tabular-nums">
              {metrics.savingsRate === null ? '—' : `${(metrics.savingsRate * 100).toFixed(1)}%`}
            </span>
          }
        />
        <MetricCell
          label="Cash coverage"
          value={
            <span className="onboarding-detail tabular-nums">
              {metrics.cashCoverage === null ? '—' : `${metrics.cashCoverage.toFixed(1)} months`}
            </span>
          }
        />
        <MetricCell
          label="Net cash"
          value={
            <span className="onboarding-detail text-foreground">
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
          <h2 id="review-accounts-title" className="onboarding-label text-foreground">
            Accounts
          </h2>
          <span className="onboarding-detail text-subtle">{accounts.length}</span>
        </div>
        <ul>
          {accounts.map((account, index) => (
            <li key={index} className="flex items-center justify-between gap-4 py-3">
              <div className="flex min-w-0 items-center gap-3">
                <AccountCardThumbnail
                  account={{
                    id: `onboarding-review-account-${index}`,
                    name: account.name,
                    card_network: account.cardNetwork ?? 'generic',
                  }}
                  artId={account.cardArtId ?? null}
                  color={account.cardColor ?? 'blue'}
                />
                <AccountLabelWithLast4
                  last4={account.cardLast4}
                  className="onboarding-detail text-foreground"
                >
                  {onAccountNameChange ? (
                    <div className="flex min-w-0 w-full flex-col gap-1">
                      <input
                        aria-label={`Account ${index + 1} name`}
                        aria-invalid={Boolean(accountNameErrors[index])}
                        aria-describedby={
                          accountNameErrors[index] ? `${accountNameErrorId}-${index}` : undefined
                        }
                        className="onboarding-detail min-w-0 w-full rounded-md border border-border px-2 py-1"
                        value={account.name}
                        onChange={(event) => onAccountNameChange(index, event.target.value)}
                      />
                      {accountNameErrors[index] ? (
                        <motion.p
                          id={`${accountNameErrorId}-${index}`}
                          role="alert"
                          className="onboarding-detail text-red-ink"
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
              <span className="onboarding-detail shrink-0 whitespace-nowrap text-foreground tabular-nums">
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
            <li className="onboarding-detail py-3 text-subtle">No accounts added</li>
          ) : null}
        </ul>
      </section>
    </article>
  )
}
