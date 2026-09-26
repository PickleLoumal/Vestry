import { captureTelemetryError, captureTelemetryEvent } from '@/lib/telemetry'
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
    liquidityClass: raw.liquidity_class as CreateAccountMorphingSubmitData['liquidityClass'],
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

function completedStateFromConflict(error: unknown): OnboardingState | null {
  if (!(error instanceof UserApiError) || error.status !== 409) return null
  if (typeof error.body !== 'object' || error.body === null || !('detail' in error.body))
    return null
  const detail = error.body.detail
  if (typeof detail !== 'object' || detail === null || !('state' in detail)) return null
  const state = normalizeOnboardingState(detail.state as OnboardingStateWire)
  return state.status === 'completed' ? state : null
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
        })
      )
    } catch (error) {
      const completedState = completedStateFromConflict(error)
      if (completedState) return completedState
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
      }>('/onboarding/complete', { expected_version: expectedVersion })
      captureTelemetryEvent('onboarding_completed', { result: 'completed' })
      return {
        state: normalizeOnboardingState(wire.state),
        entityIdsByType: wire.entity_ids_by_type,
        healthSnapshot: wire.health_snapshot,
        idempotentRetry: wire.idempotent_retry,
      }
    } catch (error) {
      let recovered = recoveredCompletion(completedStateFromConflict(error))
      if (!recovered && !(error instanceof UserApiError)) {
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
      captureTelemetryError(error, 'onboarding_complete_failed')
      throw error
    }
  },
}
