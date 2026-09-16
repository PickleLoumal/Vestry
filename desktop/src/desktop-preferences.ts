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

export interface DesktopTelemetryPreferences {
  productAnalytics: boolean
  crashReports: boolean
  consentGranted: boolean
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

export function normalizeTelemetryPreferences(value: unknown): DesktopTelemetryPreferences {
  const record = asRecord(value)
  const consentGranted = record?.consentGranted === true
  return {
    productAnalytics: consentGranted && record?.productAnalytics === true,
    crashReports: consentGranted && record?.crashReports === true,
    consentGranted,
  }
}
