import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { SIDEBAR_PREFERENCES_STORAGE_KEY, useSidebarPreferences } from './useSidebarPreferences'

describe('sidebar preferences', () => {
  beforeEach(() => window.localStorage.clear())

  it('shares atomic changes between docked and floating views and restores them after remount', () => {
    const docked = renderHook(() => useSidebarPreferences('sidebar-user'))
    const floating = renderHook(() => useSidebarPreferences('sidebar-user'))
    act(() => {
      docked.result.current[1]({ ledgerCollapsed: true })
      floating.result.current[1]((current) => ({
        collapsedGroups: [...current.collapsedGroups, 'pinned'],
      }))
      docked.result.current[1]({ groupMode: 'tag' })
    })
    expect(docked.result.current[0]).toMatchObject({
      ledgerCollapsed: true,
      groupMode: 'tag',
      collapsedGroups: ['pinned'],
    })
    expect(floating.result.current[0]).toEqual(docked.result.current[0])
    docked.unmount()
    floating.unmount()
    const restored = renderHook(() => useSidebarPreferences('sidebar-user'))
    expect(restored.result.current[0]).toMatchObject({
      ledgerCollapsed: true,
      groupMode: 'tag',
      collapsedGroups: ['pinned'],
    })
  })

  it('changes actor without inheriting the previous actor’s settings', () => {
    const { result, rerender } = renderHook(({ user }) => useSidebarPreferences(user), {
      initialProps: { user: 'first-user' },
    })
    act(() => result.current[1]({ chatsCollapsed: true, expandedGroups: ['today'] }))
    rerender({ user: 'second-user' })
    expect(result.current[0]).toMatchObject({ chatsCollapsed: false, expandedGroups: [] })
    act(() => result.current[1]({ dateFilter: '7d' }))
    rerender({ user: 'first-user' })
    expect(result.current[0]).toMatchObject({
      chatsCollapsed: true,
      dateFilter: 'all',
      expandedGroups: ['today'],
    })
  })

  it('recovers malformed storage and keeps controls usable when persistence is blocked', () => {
    window.localStorage.setItem(`${SIDEBAR_PREFERENCES_STORAGE_KEY}:broken-user`, 'null')
    const { result } = renderHook(() => useSidebarPreferences('broken-user'))
    expect(result.current[0].ledgerCollapsed).toBe(false)
    const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked storage')
    })
    act(() => result.current[1]({ ledgerCollapsed: true }))
    expect(result.current[0].ledgerCollapsed).toBe(true)
    write.mockRestore()
  })
  it('persists ordering through the existing preference owner', () => {
    const first = renderHook(() => useSidebarPreferences('ordered-user'))
    const other = renderHook(() => useSidebarPreferences('ordered-user'))
    act(() => first.result.current[1]({ pinnedSessionOrder: ['C', 'A', 'B'] }))
    expect(other.result.current[0].pinnedSessionOrder).toEqual(['C', 'A', 'B'])
    first.unmount()
    const restored = renderHook(() => useSidebarPreferences('ordered-user'))
    expect(restored.result.current[0].pinnedSessionOrder).toEqual(['C', 'A', 'B'])
  })
})
