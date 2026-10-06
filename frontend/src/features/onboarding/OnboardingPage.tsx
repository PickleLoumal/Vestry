import { readAccountCardArt, setAccountCardArt } from '@/components/accounts/accountCardArt'
import { readAccountCardColor, setAccountCardColor } from '@/components/accounts/accountCardColor'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  confirmCsvImportAccounts,
  confirmCsvImportCategories,
  getCsvImport,
  uploadCsvImport,
} from '@/features/csv-import/api'
import type {
  CsvImportAccountConfirmation,
  CsvImportCategoryTreeNode,
  CsvImportSession,
} from '@/features/csv-import/types'
import {
  acknowledgeOnboardingCompletion,
  clearCompletedOnboardingStorage,
  hasPendingOnboardingCompletion,
  markOnboardingCompletionPending,
} from '@/shared/userStorage'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import {
  type CsvOnboardingCategoryConfirmation,
  CsvOnboardingFlow,
  type CsvOnboardingPrefill,
  type CsvOnboardingStep,
  type CsvOnboardingValues,
} from './CsvOnboardingFlow'
import { useOnboarding } from './OnboardingGate'
import { onboardingApi } from './api'
import type { OnboardingState } from './types'

const ANALYSIS_COMPLETE_STATUSES = new Set(['needs_input', 'ready', 'committed'])

function wait(delay: number) {
  return new Promise((resolve) => window.setTimeout(resolve, delay))
}

async function waitForCsvAnalysis(initial: CsvImportSession): Promise<CsvImportSession> {
  let session = initial
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (session.status === 'failed') throw new Error(session.error || 'CSV analysis failed')
    if (ANALYSIS_COMPLETE_STATUSES.has(session.status)) return session
    await wait(1000)
    session = await getCsvImport(session.id)
  }
  throw new Error('CSV analysis timed out')
}

function dateRangeLabel(session: CsvImportSession): string | undefined {
  if (!session.date_range) return undefined
  return `${session.date_range.start} – ${session.date_range.end}`
}

function prefillFromSession(session: CsvImportSession): CsvOnboardingPrefill {
  const summary = session.cash_flow_summary
  return {
    fileName: session.filename,
    dateRange: dateRangeLabel(session),
    reportingCurrency:
      summary?.reporting_currency || session.mapping?.default_currency || undefined,
    averageMonthlyIncome: summary?.average_monthly_income ?? undefined,
    averageMonthlyExpenses: summary?.average_monthly_spending ?? undefined,
    incomeStability: summary?.income_stability ?? undefined,
    cashFlowAvailability: summary?.availability,
    cashFlowCompleteMonths: summary?.complete_months.length,
    cashFlowOmittedRows: summary?.omitted_rows,
    accountImportSession: session,
  }
}

function serializeAccount(account: CsvOnboardingValues['accounts'][number]) {
  return {
    name: account.name,
    account_type: account.accountType,
    currency_code: account.currencyCode,
    opening_balance: account.openingBalance ?? 0,
    opening_balance_as_of: account.openingBalanceAsOf ?? null,
    include_net_worth: account.includeNetWorth ?? true,
    liquidity_class: account.liquidityClass,
    debt_class: account.debtClass,
    notes: account.notes ?? null,
    card_network: account.cardNetwork,
    card_last4: account.cardLast4 ?? null,
    credit_card: account.creditCard ?? null,
    seed_statement: account.seedStatement ?? null,
  }
}

function serializeCategory(node: CsvImportCategoryTreeNode): CsvImportCategoryTreeNode {
  return {
    name: node.name,
    category_type: node.category_type,
    children: (node.children ?? []).map(serializeCategory),
  }
}

function serializeDraft(
  values: CsvOnboardingValues,
  prefill?: CsvOnboardingPrefill
): Record<string, unknown> {
  return {
    source: values.source,
    preferred_name: values.preferredName,
    reporting_currency: values.reportingCurrency,
    average_monthly_take_home_income: values.averageMonthlyIncome.replaceAll(',', ''),
    average_monthly_all_in_expenses: values.averageMonthlyExpenses.replaceAll(',', ''),
    income_stability: values.incomeStability,
    accounts: values.accounts.map(serializeAccount),
    manual_account_drafts: values.accountDrafts ?? [],
    categories: values.categoryTree.map(serializeCategory),
    csv_import_session_id:
      values.source === 'csv' ? (prefill?.accountImportSession?.id ?? null) : null,
  }
}

function restoredPrefill(state: OnboardingState, session?: CsvImportSession): CsvOnboardingPrefill {
  const sessionPrefill = session ? prefillFromSession(session) : {}
  return {
    ...sessionPrefill,
    preferredName: state.draft.preferred_name,
    reportingCurrency: state.draft.reporting_currency ?? sessionPrefill.reportingCurrency,
    averageMonthlyIncome:
      state.draft.average_monthly_take_home_income ?? sessionPrefill.averageMonthlyIncome,
    averageMonthlyExpenses:
      state.draft.average_monthly_all_in_expenses ?? sessionPrefill.averageMonthlyExpenses,
    incomeStability: (state.draft.income_stability ??
      sessionPrefill.incomeStability) as CsvOnboardingPrefill['incomeStability'],
    accounts: state.draft.accounts,
    accountDrafts: state.draft.manual_account_drafts,
    categoryTree: state.draft.categories,
    categories: categoryNames(state.draft.categories ?? []),
  }
}

function categoryNames(nodes: CsvImportCategoryTreeNode[]): string[] {
  return nodes.flatMap((node) => [node.name, ...categoryNames(node.children ?? [])])
}

export function OnboardingPage() {
  const { state, updateState } = useOnboarding()
  const { me, logout, updateProfile, uploadAvatar } = useUserAuth()
  const navigate = useNavigate()
  const stateRef = useRef(state)
  const uploadedAvatarFileRef = useRef<File | null>(null)
  const [restoredSession, setRestoredSession] = useState<CsvImportSession | undefined>()
  const [restoring, setRestoring] = useState(
    state.draft.source === 'csv' && Boolean(state.draft.csv_import_session_id)
  )
  const [restoreError, setRestoreError] = useState<string | null>(null)
  // Drafts saved on the retired source picker resume at account setup.
  const restoredStep =
    state.currentStep === 'source'
      ? state.draft.source === 'csv'
        ? 'upload'
        : 'manual-account'
      : (state.currentStep ?? 'profile-setup')

  useEffect(() => {
    stateRef.current = state
  }, [state])

  useEffect(() => {
    const sessionId = state.draft.csv_import_session_id
    if (state.draft.source !== 'csv' || !sessionId || restoredSession?.id === sessionId) {
      setRestoring(false)
      return
    }
    let active = true
    setRestoring(true)
    getCsvImport(sessionId)
      .then((session) => {
        if (active) setRestoredSession(session)
      })
      .catch(() => {
        if (active) setRestoreError('We could not restore your CSV import. Upload it again.')
      })
      .finally(() => {
        if (active) setRestoring(false)
      })
    return () => {
      active = false
    }
  }, [restoredSession?.id, state.draft.csv_import_session_id, state.draft.source])

  const checkpoint = async (
    step: CsvOnboardingStep,
    values: CsvOnboardingValues,
    prefill?: CsvOnboardingPrefill
  ) => {
    if (step === 'complete' || step === 'profile') return
    if (stateRef.current.status === 'completed') return
    if (me && values.timezone !== me.timezone) {
      await updateProfile({
        username: me.username,
        displayName: me.displayName,
        avatarUrl: me.avatarUrl,
        timezone: values.timezone,
      })
    }
    if (values.profilePhoto && uploadedAvatarFileRef.current !== values.profilePhoto) {
      await uploadAvatar(values.profilePhoto)
      uploadedAvatarFileRef.current = values.profilePhoto
    }
    const next = await onboardingApi.saveDraft(
      step,
      serializeDraft(values, prefill),
      stateRef.current.version
    )
    if (me) {
      for (const account of values.accounts) {
        if (account.cardColor)
          setAccountCardColor(`onboarding:${me.id}:${account.name.trim()}`, account.cardColor)
        if (account.cardArtId !== undefined) {
          try {
            setAccountCardArt(`onboarding:${me.id}:${account.name.trim()}`, account.cardArtId)
          } catch {
            toast.error(
              'Your account was saved, but its card face could not be saved on this device.'
            )
          }
        }
      }
    }
    stateRef.current = next
    updateState(next)
  }

  if (restoring) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FBFBFC] text-sm text-zinc-500">
        Restoring your setup…
      </div>
    )
  }

  const prefill = restoredPrefill(state, restoredSession)
  prefill.timezone = me?.timezone
  if (me && prefill.accounts) {
    prefill.accounts = prefill.accounts.map((account) => ({
      ...account,
      cardColor: readAccountCardColor(`onboarding:${me.id}:${account.name.trim()}`),
      cardArtId: readAccountCardArt(`onboarding:${me.id}:${account.name.trim()}`),
    }))
  }
  return (
    <>
      {restoreError ? (
        <div role="alert" className="fixed inset-x-0 top-20 z-50 text-center text-sm text-red-600">
          {restoreError}
        </div>
      ) : null}
      <CsvOnboardingFlow
        includeProfileSetup
        accountEmail={me?.username}
        onLogout={async () => {
          await logout()
          navigate('/login', { replace: true })
        }}
        initialSource={state.draft.source}
        initialStep={
          me && state.status === 'completed' && hasPendingOnboardingCompletion(me.id)
            ? 'complete'
            : restoredStep
        }
        prefill={prefill}
        onCheckpoint={checkpoint}
        onAnalyzeCsv={async (file) => {
          let session = await waitForCsvAnalysis(await uploadCsvImport(file, true, undefined, true))
          if ((session.account_matches?.length ?? 0) === 0) {
            session = await confirmCsvImportAccounts(session.id, {
              version: session.version,
              accounts: [],
            })
          }
          setRestoredSession(session)
          return { ...prefill, ...prefillFromSession(session) }
        }}
        onConfirmCsvAccounts={async (accounts: CsvImportAccountConfirmation[]) => {
          if (!restoredSession) throw new Error('CSV import is not available')
          const session = await confirmCsvImportAccounts(restoredSession.id, {
            version: restoredSession.version,
            accounts,
          })
          setRestoredSession(session)
          return { ...prefill, ...prefillFromSession(session) }
        }}
        onConfirmCsvCategories={async (payload: CsvOnboardingCategoryConfirmation) => {
          if (!restoredSession) throw new Error('CSV import is not available')
          const session = await confirmCsvImportCategories(restoredSession.id, {
            version: restoredSession.version,
            source: payload.source,
            strategy_id: payload.strategyId,
            tree: payload.tree,
          })
          setRestoredSession(session)
          return { ...prefill, ...prefillFromSession(session) }
        }}
        onComplete={async (values) => {
          if (!me) throw new Error('Authenticated user is unavailable')
          await updateProfile({
            username: me.username,
            displayName: values.preferredName.trim(),
            avatarUrl: me.avatarUrl,
            timezone: values.timezone,
          })
          if (values.profilePhoto && uploadedAvatarFileRef.current !== values.profilePhoto) {
            await uploadAvatar(values.profilePhoto)
            uploadedAvatarFileRef.current = values.profilePhoto
          }
          const result = await onboardingApi.complete(stateRef.current.version)
          // Manual completion returns account IDs in draft order (_apply_accounts).
          if (values.source === 'manual') {
            values.accounts.forEach((account, index) => {
              const id = result.entityIdsByType.accounts?.[index]
              if (id)
                setAccountCardColor(
                  id,
                  account.cardColor ??
                    readAccountCardColor(`onboarding:${me.id}:${account.name.trim()}`)
                )
              if (id) {
                try {
                  setAccountCardArt(
                    id,
                    account.cardArtId === undefined
                      ? readAccountCardArt(`onboarding:${me.id}:${account.name.trim()}`)
                      : account.cardArtId
                  )
                } catch {
                  toast.error(
                    'Account created, but its card face could not be saved on this device.'
                  )
                }
              }
            })
          }
          clearCompletedOnboardingStorage(me.id)
          markOnboardingCompletionPending(me.id)
          stateRef.current = result.state
          updateState(result.state)
        }}
        onEnterApp={() => {
          if (!me) return
          acknowledgeOnboardingCompletion(me.id)
          navigate('/chat', { replace: true })
        }}
      />
    </>
  )
}
