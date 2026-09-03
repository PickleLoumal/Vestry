export const ACTIVE_CSV_IMPORT_STORAGE_KEY = 'vestry:active-csv-import'
export const CHAT_DRAFT_STORAGE_PREFIX = 'vestry_chat_draft:'
export const GETTING_STARTED_CHECKLIST_STORAGE_PREFIX = 'vestry_getting_started_v2'
export const FIRST_ENTRY_WELCOME_STORAGE_PREFIX = 'vestry_first_entry_welcome_v1'
export const ONBOARDING_COMPLETION_PENDING_PREFIX = 'vestry_onboarding_completion_pending'
export const SESSION_STORAGE_KEY = 'vestry_active_session'

export function scopedUserStorageKey(baseKey: string, userId: string): string {
  return `${baseKey}:${userId}`
}

export function clearCompletedOnboardingStorage(userId: string): void {
  if (typeof window === 'undefined') return

  window.localStorage.removeItem(
    scopedUserStorageKey(GETTING_STARTED_CHECKLIST_STORAGE_PREFIX, userId)
  )
  window.localStorage.removeItem(scopedUserStorageKey(FIRST_ENTRY_WELCOME_STORAGE_PREFIX, userId))
  window.localStorage.removeItem(scopedUserStorageKey(SESSION_STORAGE_KEY, userId))
  window.localStorage.removeItem(ACTIVE_CSV_IMPORT_STORAGE_KEY)

  const userSuffix = `:${userId}`
  for (let index = window.localStorage.length - 1; index >= 0; index -= 1) {
    const key = window.localStorage.key(index)
    if (key?.startsWith(CHAT_DRAFT_STORAGE_PREFIX) && key.endsWith(userSuffix)) {
      window.localStorage.removeItem(key)
    }
  }
}

export function hasSeenFirstEntryWelcome(userId: string): boolean {
  if (typeof window === 'undefined') return false
  return (
    window.localStorage.getItem(
      scopedUserStorageKey(FIRST_ENTRY_WELCOME_STORAGE_PREFIX, userId)
    ) === '1'
  )
}

export function markFirstEntryWelcomeSeen(userId: string): void {
  window.localStorage.setItem(scopedUserStorageKey(FIRST_ENTRY_WELCOME_STORAGE_PREFIX, userId), '1')
}

export function markOnboardingCompletionPending(userId: string): void {
  window.localStorage.setItem(
    scopedUserStorageKey(ONBOARDING_COMPLETION_PENDING_PREFIX, userId),
    '1'
  )
}

export function hasPendingOnboardingCompletion(userId: string): boolean {
  if (typeof window === 'undefined') return false
  return (
    window.localStorage.getItem(
      scopedUserStorageKey(ONBOARDING_COMPLETION_PENDING_PREFIX, userId)
    ) === '1'
  )
}

export function acknowledgeOnboardingCompletion(userId: string): void {
  window.localStorage.removeItem(scopedUserStorageKey(ONBOARDING_COMPLETION_PENDING_PREFIX, userId))
}
