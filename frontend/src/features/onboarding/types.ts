export const ONBOARDING_STEPS = ['profile_goals', 'accounts', 'categories', 'budget'] as const

export type OnboardingStep = (typeof ONBOARDING_STEPS)[number]
export type OnboardingStatus = 'not_started' | 'in_progress' | 'completed'
export type OnboardingStepStatus = 'pending' | 'draft' | 'confirmed'
export type OnboardingLocale =
  | 'en'
  | 'zh-Hans'
  | 'zh-Hant'
  | 'es'
  | 'fr'
  | 'de'
  | 'pt'
  | 'ja'
  | 'ko'
export type OnboardingProfileFocus = 'about_me' | 'style' | 'goals' | 'profile_ready'
export type OnboardingSection =
  | 'about_me'
  | 'style'
  | 'goals'
  | 'accounts'
  | 'categories'
  | 'budget'
export type OnboardingDraft = Record<string, unknown>

export interface OnboardingStepState {
  step: OnboardingStep
  status: OnboardingStepStatus
  draft: OnboardingDraft | null
  version: number
  confirmedEntityIds: string[]
}

export interface OnboardingState {
  status: OnboardingStatus
  currentStep: OnboardingStep | null
  sessionId: string | null
  steps: OnboardingStepState[]
  createdAt: string | null
  updatedAt: string | null
  completedAt: string | null
  locale: OnboardingLocale | null
  welcomeCompleted: boolean
  profileFocus: OnboardingProfileFocus
  sectionCompletion: Record<OnboardingSection, number>
}

export interface OnboardingStateWire {
  status: OnboardingStatus
  current_step: OnboardingStep | null
  session_id: string | null
  steps: Array<{
    step: OnboardingStep
    status: OnboardingStepStatus
    draft: OnboardingDraft | null
    version: number
    confirmed_entity_ids: string[]
  }>
  created_at: string | null
  updated_at: string | null
  completed_at: string | null
  locale?: OnboardingLocale | null
  welcome_completed?: boolean
  profile_focus?: OnboardingProfileFocus
  section_completion?: Record<OnboardingSection, number>
}

export interface OnboardingConfirmResult {
  state: OnboardingState
  confirmedStep: OnboardingStep
  createdEntityIds: string[]
  idempotentRetry: boolean
}

export interface OnboardingConfirmResultWire {
  state: OnboardingStateWire
  confirmed_step: OnboardingStep
  created_entity_ids: string[]
  idempotent_retry: boolean
}
