import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  CHAT_MODEL_PREFERENCES_KEY,
  normalizeChatModelPreferences,
  useChatModelPreferences,
} from './useChatModelPreferences'

beforeEach(() => window.localStorage.clear())

describe('chat model preferences', () => {
  it('migrates retired modes and discards obsolete model visibility preferences', () => {
    const preferences = normalizeChatModelPreferences({
      defaultModeId: 'deepseek-v4-flash-vision-exp-effort-max',
      enabledModelKeys: ['unknown', 'deepseek-v4-pro', 'deepseek-v4-pro'],
      pinnedModelKeys: ['unknown', 'deepseek-v4-pro'],
    })
    expect(preferences.defaultModeId).toBe('deepseek-flash-effort-max')
    expect(preferences).not.toHaveProperty('enabledModelKeys')
    expect(preferences).not.toHaveProperty('pinnedModelKeys')
    expect(
      normalizeChatModelPreferences({ defaultModeId: 'fake', enabledModelKeys: [] })
    ).toEqual({ defaultModeId: 'deepseek-flash-effort-high' })
  })

  it('synchronizes mounted consumers, survives remount, and isolates accounts', () => {
    const first = renderHook(({ userId }) => useChatModelPreferences(userId), {
      initialProps: { userId: 'a' },
    })
    const second = renderHook(() => useChatModelPreferences('a'))
    act(() =>
      first.result.current.updatePreferences({
        defaultModeId: 'deepseek-v4-pro-effort-max',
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
  })

  it('restores an old DeepSeek-only preference and drops the stale whitelist on save', () => {
    const key = `${CHAT_MODEL_PREFERENCES_KEY}:a`
    window.localStorage.setItem(key, JSON.stringify({
      defaultModeId: 'deepseek-v4-pro-effort-low',
      enabledModelKeys: ['deepseek-flash', 'deepseek-v4-pro'],
    }))
    const { result } = renderHook(() => useChatModelPreferences('a'))
    expect(result.current.preferences).toEqual({ defaultModeId: 'deepseek-v4-pro-effort-low' })
    act(() => result.current.updatePreferences({ defaultModeId: 'openai:gpt-6.1-terra:effort:none' }))
    expect(JSON.parse(window.localStorage.getItem(key)!)).toEqual({
      defaultModeId: 'openai:gpt-6.1-terra:effort:none',
    })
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
