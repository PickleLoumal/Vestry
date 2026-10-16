import { renderHook } from '@testing-library/react'
import type { Notification } from '@/shared/api/generated/model'
import { expect, it } from 'vitest'
import { useNotificationGroups } from './useNotificationGroups'

const unread = { id: 1, read_at: null } as Notification
const read = { id: 2, read_at: '2026-10-17T00:00:00Z' } as Notification

it('keeps first-seen groups during refresh and assigns newly loaded rows independently', () => {
  const { result, rerender } = renderHook(
    ({ items }) => useNotificationGroups(items, 'all', false),
    { initialProps: { items: [unread, read] } }
  )
  rerender({ items: [{ ...unread, read_at: read.read_at }, read, { ...unread, id: 3 }] })
  expect(result.current.map((group) => [group.label, group.items.map((item) => item.id)])).toEqual([
    ['Unread', [1, 3]],
    ['Read', [2]],
  ])
})

it('waits for real filter data before resetting placement', () => {
  const { result, rerender } = renderHook(
    ({ items, scope, placeholder }) => useNotificationGroups(items, scope, placeholder),
    { initialProps: { items: [unread, read], scope: 'all', placeholder: false } }
  )
  const items = [{ ...unread, read_at: read.read_at }, read]
  rerender({ items, scope: 'all', placeholder: false })
  rerender({ items, scope: 'budget', placeholder: true })
  expect(result.current[0].label).toBe('Unread')
  rerender({ items, scope: 'budget', placeholder: false })
  expect(result.current).toEqual([{ label: null, items }])
})

it('does not retain removed notifications and captures a fresh state on remount', () => {
  const view = renderHook(({ items }) => useNotificationGroups(items, 'all', false), {
    initialProps: { items: [unread, read] },
  })
  view.rerender({ items: [read] })
  expect(view.result.current).toEqual([{ label: null, items: [read] }])
  view.unmount()
  const reopened = renderHook(() =>
    useNotificationGroups([{ ...unread, read_at: read.read_at }], 'all', false)
  )
  expect(reopened.result.current[0].label).toBeNull()
})
