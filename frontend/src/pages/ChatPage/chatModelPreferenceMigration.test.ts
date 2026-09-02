import { describe, expect, it } from 'vitest'

import { migrateStoredDeepSeekModelPreference } from './chatModelPreferenceMigration'

function migrate(value: string | null, version: string | null = null) {
  const storage = new Map<string, string>()
  const writes: [string, string][] = []
  if (value !== null) storage.set('model', value)
  if (version !== null) storage.set('model:deepseek-reasoning-schema', version)
  const migrated = migrateStoredDeepSeekModelPreference({
    modelKey: 'model',
    read: (key) => storage.get(key) ?? null,
    write: (key, next) => {
      writes.push([key, next])
      storage.set(key, next)
    },
  })
  return { migrated, storage, writes }
}

describe('DeepSeek model preference migration', () => {
  it.each([
    ['deepseek-v4-flash-effort-none', 'deepseek-v4-flash-vision-exp-effort-low'],
    ['deepseek-v4-flash-effort-low', 'deepseek-v4-flash-vision-exp-effort-low'],
    ['deepseek-v4-flash-effort-medium', 'deepseek-v4-flash-vision-exp-effort-high'],
    ['deepseek-v4-flash-effort-high', 'deepseek-v4-flash-vision-exp-effort-high'],
    ['deepseek-v4-flash-effort-xhigh', 'deepseek-v4-flash-vision-exp-effort-high'],
    ['deepseek-v4-flash-effort-max', 'deepseek-v4-flash-vision-exp-effort-max'],
    ['deepseek-v4-pro-effort-none', 'deepseek-v4-pro-effort-low'],
    ['deepseek-v4-pro-effort-medium', 'deepseek-v4-pro-effort-high'],
    ['deepseek-v4-pro-effort-xhigh', 'deepseek-v4-pro-effort-high'],
  ])('rewrites %s to %s', (legacy, canonical) => {
    const result = migrate(legacy)
    expect(result.migrated).toBe(canonical)
    expect(result.storage.get('model')).toBe(canonical)
    expect(result.storage.get('model:deepseek-reasoning-schema')).toBe('2')
  })

  it('leaves canonical and unrelated values unchanged', () => {
    expect(migrate('deepseek-v4-pro-effort-max').migrated).toBe('deepseek-v4-pro-effort-max')
    expect(migrate('glm-thinking').migrated).toBe('glm-thinking')
    expect(migrate(null).migrated).toBeNull()
  })

  it('canonicalizes a restored legacy value before reaffirming the audit marker', () => {
    const result = migrate('deepseek-v4-pro-effort-none', '1')

    expect(result.migrated).toBe('deepseek-v4-pro-effort-low')
    expect(result.writes).toEqual([
      ['model', 'deepseek-v4-pro-effort-low'],
      ['model:deepseek-reasoning-schema', '2'],
    ])
  })

  it('does no storage work after a canonical cutover', () => {
    expect(migrate('deepseek-v4-flash-vision-exp-effort-low', '2').writes).toEqual([])
  })
})
