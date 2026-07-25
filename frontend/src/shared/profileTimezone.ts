let activeProfileTimezone: string | null = null

export function setActiveProfileTimezone(timezone: string | null): void {
  const normalized = timezone?.trim() ?? ''
  activeProfileTimezone = normalized || null
}

export function getActiveProfileTimezone(): string {
  if (!activeProfileTimezone) {
    throw new Error('Authenticated user profile is missing a timezone')
  }
  return activeProfileTimezone
}
