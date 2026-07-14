export const ONBOARDING_STEPS = [
  'baseline',
  'profile',
  'accounts',
  'categories',
  'budget',
  'review',
] as const

export type OnboardingStep = (typeof ONBOARDING_STEPS)[number]
export type OnboardingStatus = 'not_started' | 'in_progress' | 'completed'
export type OnboardingStepStatus = 'pending' | 'draft' | 'reviewed' | 'confirmed'
export type OnboardingFormFieldStatus = 'completed' | 'current' | 'pending' | 'locked'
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

export interface OnboardingFormFieldProgress {
  key: string
  step: OnboardingStep
  status: OnboardingFormFieldStatus
}

export interface OnboardingFormProgress {
  currentField: string | null
  completed: number
  total: number
  currentStepIndex: number | null
  fields: OnboardingFormFieldProgress[]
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
  formProgress?: OnboardingFormProgress | null
  completionEntityIdsByType?: Record<string, string[]>
  initialHealthSnapshot?: OnboardingHealthSnapshot | null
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
  form_progress?: {
    current_field: string | null
    completed: number
    total: number
    current_step_index: number | null
    fields: Array<{
      key: string
      step: OnboardingStep
      status: OnboardingFormFieldStatus
    }>
  }
  completion_entity_ids_by_type?: Record<string, string[]>
  initial_health_snapshot?: OnboardingHealthSnapshot | null
}

export interface OnboardingHealthMetric {
  value: number | null
  status: string
  source: string
}

export interface OnboardingHealthSnapshot {
  metrics: Record<string, OnboardingHealthMetric>
  risks: Array<{ risk: string; severity: number }>
  first_action: { risk: string; severity: number }
  source_legend: Record<string, string>
}

export interface OnboardingReviewResult {
  state: OnboardingState
  reviewedStep: OnboardingStep
  idempotentRetry: boolean
}

export interface OnboardingCompleteResult {
  state: OnboardingState
  entityIdsByType: Record<string, string[]>
  healthSnapshot: OnboardingHealthSnapshot
  idempotentRetry: boolean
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
