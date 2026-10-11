import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  CHAT_MODEL_PREFERENCES_KEY,
  enabledChatModels,
  normalizeChatModelPreferences,
  useChatModelPreferences,
} from './useChatModelPreferences'

beforeEach(() => window.localStorage.clear())

describe('chat model preferences', () => {
  it('migrates retired modes, removes unknown models, and keeps the default enabled', () => {
    const preferences = normalizeChatModelPreferences({
      defaultModeId: 'deepseek-v4-flash-vision-exp-effort-max',
      enabledModelKeys: ['unknown', 'deepseek-v4-pro', 'deepseek-v4-pro'],
      pinnedModelKeys: ['unknown', 'deepseek-v4-pro'],
    })
    expect(preferences.defaultModeId).toBe('deepseek-flash-effort-max')
    expect(preferences.enabledModelKeys).toEqual(['deepseek-v4-pro', 'deepseek-flash'])
    expect(preferences).not.toHaveProperty('pinnedModelKeys')
    expect(enabledChatModels(preferences).map((model) => model.key)).toEqual([
      'deepseek-flash',
      'deepseek-v4-pro',
    ])
    expect(
      normalizeChatModelPreferences({ defaultModeId: 'fake', enabledModelKeys: [] })
        .enabledModelKeys
    ).toEqual(['deepseek-flash'])
  })

  it('synchronizes mounted consumers, survives remount, and isolates accounts', () => {
    const first = renderHook(({ userId }) => useChatModelPreferences(userId), {
      initialProps: { userId: 'a' },
    })
    const second = renderHook(() => useChatModelPreferences('a'))
    act(() =>
      first.result.current.updatePreferences({
        defaultModeId: 'deepseek-v4-pro-effort-max',
        enabledModelKeys: [],
      })
    )
    expect(second.result.current.preferences.defaultModeId).toBe('deepseek-v4-pro-effort-max')
    first.rerender({ userId: 'b' })
    expect(first.result.current.preferences.defaultModeId).toBe('deepseek-flash-effort-high')
    act(() =>
      first.result.current.updatePreferences({ defaultModeId: 'deepseek-flash-effort-low' })
    )
    expect(second.result.current.preferences.defaultModeId).toBe('deepseek-v4-pro-effort-max')
    second.unmount()
    const restored = renderHook(() => useChatModelPreferences('a'))
    expect(restored.result.current.preferences.defaultModeId).toBe('deepseek-v4-pro-effort-max')
    expect(restored.result.current.providers.map((model) => model.key)).toEqual(['deepseek-v4-pro'])
  })

  it('syncs cross-window changes and recovers corrupt storage', () => {
    const key = `${CHAT_MODEL_PREFERENCES_KEY}:a`
    window.localStorage.setItem(key, '{bad')
    const { result } = renderHook(() => useChatModelPreferences('a'))
    expect(result.current.preferences.defaultModeId).toBe('deepseek-flash-effort-high')
    act(() => {
      window.localStorage.setItem(
        key,
        JSON.stringify({ defaultModeId: 'deepseek-v4-pro-effort-low' })
      )
      window.dispatchEvent(new StorageEvent('storage', { key }))
    })
    expect(result.current.preferences.defaultModeId).toBe('deepseek-v4-pro-effort-low')
  })

  it('does not report a failed storage write as a saved preference', () => {
    const { result } = renderHook(() => useChatModelPreferences('a'))
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    expect(() =>
      act(() => result.current.updatePreferences({ defaultModeId: 'deepseek-v4-pro-effort-max' }))
    ).toThrow('blocked')
    expect(result.current.preferences.defaultModeId).toBe('deepseek-flash-effort-high')
    spy.mockRestore()
  })
})
