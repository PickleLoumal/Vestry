export interface DesktopPreferences {
  menuBarEnabled: boolean
}

export const DEFAULT_DESKTOP_PREFERENCES: DesktopPreferences = {
  menuBarEnabled: true,
}

export function normalizeDesktopPreferences(value: unknown): DesktopPreferences {
  if (typeof value !== 'object' || value === null) {
    return { ...DEFAULT_DESKTOP_PREFERENCES }
  }

  const preferences = value as Record<string, unknown>
  return {
    menuBarEnabled:
      typeof preferences.menuBarEnabled === 'boolean'
        ? preferences.menuBarEnabled
        : DEFAULT_DESKTOP_PREFERENCES.menuBarEnabled,
  }
}
