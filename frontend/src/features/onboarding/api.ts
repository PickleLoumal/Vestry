import { userClient } from '@/lib/userClient'
import type {
  OnboardingConfirmResult,
  OnboardingConfirmResultWire,
  OnboardingDraft,
  OnboardingLocale,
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
}
