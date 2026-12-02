import aliases from '../../../../vestry/runtime/model_routing/preference_aliases.json'

export const LEGACY_DEEPSEEK_MODEL_PREFERENCES: Readonly<Record<string, string>> = aliases.modes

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
  const migrated = stored === null ? null : (LEGACY_DEEPSEEK_MODEL_PREFERENCES[stored] ?? stored)
  if (migrated !== null && migrated !== stored) write(modelKey, migrated)
  return migrated
}
