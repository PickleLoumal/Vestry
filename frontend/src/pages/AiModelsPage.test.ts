import { beforeEach, describe, expect, it, vi } from 'vitest'

const customFetch = vi.hoisted(() => vi.fn())

vi.mock('@/shared/api', () => ({ customFetch }))

import { hasPersistedOverrides, modeIdForSlot, resetModelPreferences } from './AiModelsPage'

describe('AI model preference contracts', () => {
  beforeEach(() => {
    customFetch.mockReset()
  })

  it('resets persisted overrides with an empty slot payload', async () => {
    customFetch.mockResolvedValue({ version: 1, slots: [] })

    await resetModelPreferences()

    expect(customFetch).toHaveBeenCalledWith('/agents/model-preferences', {
      method: 'PUT',
      body: { slots: [] },
    })
  })

  it('only enables reset for persisted override sources', () => {
    expect(hasPersistedOverrides([{ source: 'catalog' }])).toBe(false)
    expect(hasPersistedOverrides([{ source: 'settings' }])).toBe(false)
    expect(hasPersistedOverrides([{ source: 'override' }])).toBe(true)
  })

  it('rejects a missing mode instead of inventing a runtime profile', () => {
    expect(() =>
      modeIdForSlot({
        provider: 'qwen',
        model: 'Qwen3.6-27B',
        mode: null,
      })
    ).toThrow('missing a matching runtime mode')
  })
})
