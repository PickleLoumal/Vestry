/** Storage-bound cutover that never exposes retired DeepSeek IDs to the selector. */
const DEEPSEEK_REASONING_PREFERENCE_SCHEMA_VERSION = '3'
export const LEGACY_DEEPSEEK_MODEL_PREFERENCES: Readonly<Record<string, string>> = {
  ...Object.fromEntries(
    ['deepseek-v4-flash', 'deepseek-v4-flash-vision-exp'].flatMap((model) =>
      Object.entries({
        none: 'low',
        minimal: 'low',
        low: 'low',
        medium: 'high',
        high: 'high',
        xhigh: 'high',
        max: 'max',
      }).map(([oldEffort, effort]) => [
        `${model}-effort-${oldEffort}`,
        `deepseek-flash-effort-${effort}`,
      ])
    )
  ),
  'deepseek-v4-pro-effort-none': 'deepseek-v4-pro-effort-low',
  'deepseek-v4-pro-effort-medium': 'deepseek-v4-pro-effort-high',
  'deepseek-v4-pro-effort-xhigh': 'deepseek-v4-pro-effort-high',
}

export function migrateStoredDeepSeekModelPreference({
  modelKey,
  read,
  write,
}: {
  modelKey: string
  read: (key: string) => string | null
  write: (key: string, value: string) => void
}): string | null {
  const stored = read(modelKey)
  const versionKey = `${modelKey}:deepseek-reasoning-schema`
  const migrated = stored === null ? null : (LEGACY_DEEPSEEK_MODEL_PREFERENCES[stored] ?? stored)
  const requiresRewrite = migrated !== null && migrated !== stored
  if (requiresRewrite) write(modelKey, migrated)
  if (requiresRewrite || read(versionKey) !== DEEPSEEK_REASONING_PREFERENCE_SCHEMA_VERSION) {
    // The marker is an audit fence, not a read-time alias gate. Write it only
    // after the stored model is canonical so an interrupted cutover retries.
    write(versionKey, DEEPSEEK_REASONING_PREFERENCE_SCHEMA_VERSION)
  }
  return migrated
}
