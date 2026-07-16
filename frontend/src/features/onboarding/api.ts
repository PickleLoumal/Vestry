import { captureTelemetryError, captureTelemetryEvent } from '@/lib/telemetry'
import { userClient } from '@/lib/userClient'
import type {
  OnboardingCompleteResult,
  OnboardingConfirmResult,
  OnboardingConfirmResultWire,
  OnboardingDraft,
  OnboardingHealthSnapshot,
  OnboardingLocale,
  OnboardingReviewResult,
  OnboardingState,
  OnboardingStateWire,
  OnboardingStep,
} from './types'

export function normalizeOnboardingState(wire: OnboardingStateWire): OnboardingState {
  return {
    status: wire.status,
    currentStep: wire.current_step,
    sessionId: wire.session_id,
    steps: wire.steps.map((step) => ({
      step: step.step,
      status: step.status,
      draft: step.draft,
      version: step.version,
      confirmedEntityIds: step.confirmed_entity_ids,
    })),
    createdAt: wire.created_at,
    updatedAt: wire.updated_at,
    completedAt: wire.completed_at,
    locale: wire.locale ?? null,
    welcomeCompleted: wire.welcome_completed ?? false,
    profileFocus: wire.profile_focus ?? 'about_me',
    sectionCompletion: wire.section_completion ?? {
      about_me: 0,
      style: 0,
      goals: 0,
      accounts: 0,
      categories: 0,
      budget: 0,
    },
    formProgress: wire.form_progress
      ? {
          currentField: wire.form_progress.current_field,
          completed: wire.form_progress.completed,
          total: wire.form_progress.total,
          currentStepIndex: wire.form_progress.current_step_index,
          fields: wire.form_progress.fields,
        }
      : null,
    completionEntityIdsByType: wire.completion_entity_ids_by_type ?? {},
    initialHealthSnapshot: wire.initial_health_snapshot ?? null,
  }
}

export const onboardingApi = {
  async getState(): Promise<OnboardingState> {
    return normalizeOnboardingState(await userClient.get<OnboardingStateWire>('/onboarding/state'))
  },
  async start(): Promise<OnboardingState> {
    return normalizeOnboardingState(await userClient.post<OnboardingStateWire>('/onboarding/start'))
  },
  async saveWelcome(locale: OnboardingLocale): Promise<OnboardingState> {
    return normalizeOnboardingState(
      await userClient.put<OnboardingStateWire>('/onboarding/welcome', { locale })
    )
  },
  async saveDraft(
    step: OnboardingStep,
    draft: OnboardingDraft,
    expectedVersion: number
  ): Promise<OnboardingState> {
    return normalizeOnboardingState(
      await userClient.put<OnboardingStateWire>(`/onboarding/stages/${step}/draft`, {
        draft,
        expected_version: expectedVersion,
      })
    )
  },
  async confirm(step: OnboardingStep, expectedVersion: number): Promise<OnboardingConfirmResult> {
    const wire = await userClient.post<OnboardingConfirmResultWire>(
      `/onboarding/stages/${step}/confirm`,
      { expected_version: expectedVersion }
    )
    return {
      state: normalizeOnboardingState(wire.state),
      confirmedStep: wire.confirmed_step,
      createdEntityIds: wire.created_entity_ids,
      idempotentRetry: wire.idempotent_retry,
    }
  },
  async review(step: OnboardingStep, expectedVersion: number): Promise<OnboardingReviewResult> {
    const wire = await userClient.post<{
      state: OnboardingStateWire
      reviewed_step: OnboardingStep
      idempotent_retry: boolean
    }>(`/onboarding/stages/${step}/review`, { expected_version: expectedVersion })
    return {
      state: normalizeOnboardingState(wire.state),
      reviewedStep: wire.reviewed_step,
      idempotentRetry: wire.idempotent_retry,
    }
  },
  async complete(stageVersions: Record<OnboardingStep, number>): Promise<OnboardingCompleteResult> {
    try {
      const wire = await userClient.post<{
        state: OnboardingStateWire
        entity_ids_by_type: Record<string, string[]>
        health_snapshot: OnboardingHealthSnapshot
        idempotent_retry: boolean
      }>('/onboarding/complete', { stage_versions: stageVersions })
      captureTelemetryEvent('onboarding_completed', { result: 'completed' })
      return {
        state: normalizeOnboardingState(wire.state),
        entityIdsByType: wire.entity_ids_by_type,
        healthSnapshot: wire.health_snapshot,
        idempotentRetry: wire.idempotent_retry,
      }
    } catch (error) {
      captureTelemetryError(error, 'onboarding_complete_failed')
      throw error
    }
  },
}
