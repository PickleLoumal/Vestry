/** Storage-bound cutover that never exposes retired DeepSeek IDs to the selector. */
const DEEPSEEK_REASONING_PREFERENCE_SCHEMA_VERSION = '2'
const LEGACY_DEEPSEEK_MODEL_PREFERENCES: Readonly<Record<string, string>> = {
  'deepseek-v4-flash-effort-none': 'deepseek-v4-flash-vision-exp-effort-low',
  'deepseek-v4-flash-effort-minimal': 'deepseek-v4-flash-vision-exp-effort-low',
  'deepseek-v4-flash-effort-low': 'deepseek-v4-flash-vision-exp-effort-low',
  'deepseek-v4-flash-effort-medium': 'deepseek-v4-flash-vision-exp-effort-high',
  'deepseek-v4-flash-effort-high': 'deepseek-v4-flash-vision-exp-effort-high',
  'deepseek-v4-flash-effort-xhigh': 'deepseek-v4-flash-vision-exp-effort-high',
  'deepseek-v4-flash-effort-max': 'deepseek-v4-flash-vision-exp-effort-max',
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
