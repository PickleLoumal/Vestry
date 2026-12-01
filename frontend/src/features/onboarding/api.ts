import { captureTelemetryError, captureTelemetryEvent } from '@/lib/telemetry'
import { getApiFailureReporting } from '@/lib/apiFailureReporting'
import { UserApiError, userClient } from '@/lib/userClient'
import type { CreateAccountMorphingSubmitData } from '@/pages/AccountsPage/CreateAccountMorphingForm'
import type {
  OnboardingCompleteResult,
  OnboardingDraft,
  OnboardingHealthSnapshot,
  OnboardingState,
  OnboardingStateWire,
  OnboardingStep,
} from './types'

function normalizeAccount(raw: Record<string, unknown>): CreateAccountMorphingSubmitData {
  return {
    name: String(raw.name ?? ''),
    accountType: raw.account_type as 'asset' | 'liability' | 'credit_card',
    currencyCode: String(raw.currency_code ?? ''),
    openingBalance: raw.opening_balance as number | undefined,
    openingBalanceAsOf: raw.opening_balance_as_of as string | undefined,
    includeNetWorth: raw.include_net_worth as boolean | undefined,
    isLiquid: raw.is_liquid as CreateAccountMorphingSubmitData['isLiquid'],
    debtClass: raw.debt_class as CreateAccountMorphingSubmitData['debtClass'],
    notes: raw.notes as string | undefined,
    cardNetwork: (raw.card_network ?? 'generic') as
      | 'generic'
      | 'visa'
      | 'mastercard'
      | 'amex'
      | 'unionpay'
      | 'jcb',
    cardLast4: raw.card_last4 as string | null | undefined,
    creditCard: raw.credit_card as CreateAccountMorphingSubmitData['creditCard'],
    seedStatement: raw.seed_statement as CreateAccountMorphingSubmitData['seedStatement'],
  }
}

function normalizeDraft(raw: OnboardingStateWire['draft']): OnboardingDraft {
  return {
    ...raw,
    accounts: Array.isArray(raw.accounts)
      ? raw.accounts.map((account) =>
          normalizeAccount(account as unknown as Record<string, unknown>)
        )
      : [],
  }
}

export function normalizeOnboardingState(wire: OnboardingStateWire): OnboardingState {
  return {
    status: wire.status,
    currentStep: wire.current_step,
    version: wire.version,
    draft: normalizeDraft(wire.draft),
    createdAt: wire.created_at,
    updatedAt: wire.updated_at,
    completedAt: wire.completed_at,
    completionEntityIdsByType: wire.completion_entity_ids_by_type ?? {},
    initialHealthSnapshot: wire.initial_health_snapshot ?? null,
  }
}

async function fetchOnboardingState(): Promise<OnboardingState> {
  return normalizeOnboardingState(await userClient.get<OnboardingStateWire>('/onboarding/state'))
}

function completedConflict(error: unknown) {
  if (!(error instanceof UserApiError) || error.status !== 409) return null
  const detail = (error.body as { detail?: { code?: string; state?: OnboardingStateWire } } | null)?.detail
  if (detail?.state?.status !== 'completed' || !detail.state.draft) return null
  try {
    return { code: detail.code, state: normalizeOnboardingState(detail.state) }
  } catch {
    // Preserve the original HTTP failure, including the malformed response.
    return null
  }
}

// The API returns the completed state for a stale draft. A missing completion snapshot is actionable.
const conflictOptions = {
  isExpectedError(error: UserApiError) {
    const detail = completedConflict(error)
    return detail?.code === 'draft_version_conflict' && Boolean(detail.state.initialHealthSnapshot)
  },
}

function recoveredCompletion(state: OnboardingState | null): OnboardingCompleteResult | null {
  if (!state || state.status !== 'completed' || !state.initialHealthSnapshot) return null
  return {
    state,
    entityIdsByType: state.completionEntityIdsByType,
    healthSnapshot: state.initialHealthSnapshot,
    idempotentRetry: true,
  }
}

export const onboardingApi = {
  async getState(): Promise<OnboardingState> {
    return fetchOnboardingState()
  },
  async start(): Promise<OnboardingState> {
    return normalizeOnboardingState(await userClient.post<OnboardingStateWire>('/onboarding/start'))
  },
  async saveDraft(
    currentStep: OnboardingStep,
    draft: Record<string, unknown>,
    expectedVersion: number
  ): Promise<OnboardingState> {
    try {
      return normalizeOnboardingState(
        await userClient.put<OnboardingStateWire>('/onboarding/draft', {
          current_step: currentStep,
          draft,
          expected_version: expectedVersion,
        }, conflictOptions)
      )
    } catch (error) {
      const state = completedConflict(error)?.state
      if (state) return state
      throw error
    }
  },
  async complete(expectedVersion: number): Promise<OnboardingCompleteResult> {
    try {
      const wire = await userClient.post<{
        state: OnboardingStateWire
        entity_ids_by_type: Record<string, string[]>
        health_snapshot: OnboardingHealthSnapshot
        idempotent_retry: boolean
      }>('/onboarding/complete', { expected_version: expectedVersion }, conflictOptions)
      const state = normalizeOnboardingState(wire.state)
      captureTelemetryEvent('onboarding_completed', { result: 'completed' })
      return {
        state,
        entityIdsByType: wire.entity_ids_by_type,
        healthSnapshot: wire.health_snapshot,
        idempotentRetry: wire.idempotent_retry,
      }
    } catch (error) {
      const state = completedConflict(error)?.state
      let recovered = recoveredCompletion(state ?? null)
      const handledByHttp = getApiFailureReporting(error)
      if (!recovered && handledByHttp && !(error instanceof UserApiError)) {
        try {
          recovered = recoveredCompletion(await fetchOnboardingState())
        } catch {
          // Preserve the original ambiguous completion failure.
        }
      }
      if (recovered) {
        captureTelemetryEvent('onboarding_completed', { result: 'recovered' })
        return recovered
      }
      if (!handledByHttp) captureTelemetryError(error, 'onboarding_complete_failed')
      throw error
    }
  },
}
