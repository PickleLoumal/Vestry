import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useSidebarHoverPreview } from './useSidebarHoverPreview'

let first: HTMLButtonElement
let second: HTMLButtonElement

beforeEach(() => {
  vi.useFakeTimers()
  first = document.createElement('button')
  second = document.createElement('button')
  document.body.append(first, second)
})

afterEach(() => {
  first.remove()
  second.remove()
  vi.useRealTimers()
})

it('follows a new row immediately while deferring its data intent', () => {
  const { result } = renderHook(useSidebarHoverPreview)
  act(() => result.current.beginHover('first', first))
  act(() => vi.advanceTimersByTime(200))
  act(() => {
    result.current.endHover('first')
    result.current.beginHover('second', second)
  })
  expect(result.current.hoveredId).toBe('second')
  expect(result.current.hoverVirtualAnchor.current).toBe(second)
  expect(result.current.dataReadyId).toBe('first')
  act(() => vi.advanceTimersByTime(199))
  expect(result.current.dataReadyId).toBe('first')
  act(() => vi.advanceTimersByTime(1))
  expect(result.current.hoveredId).toBe('second')
  expect(result.current.hoverVirtualAnchor.current).toBe(second)
  expect(result.current.dataReadyId).toBe('second')
})

it('cancels a pending switch when returning to the open row', () => {
  const { result } = renderHook(useSidebarHoverPreview)
  act(() => result.current.beginHover('first', first, true))
  act(() => result.current.beginHover('second', second))
  act(() => vi.advanceTimersByTime(100))
  act(() => result.current.beginHover('first', first))
  act(() => vi.advanceTimersByTime(300))
  expect(result.current.hoveredId).toBe('first')
})

it('closes after leaving a pending row instead of stranding the previous preview', () => {
  const { result } = renderHook(useSidebarHoverPreview)
  act(() => result.current.beginHover('first', first, true))
  act(() => result.current.beginHover('second', second))
  act(() => result.current.endHover('second'))
  act(() => vi.advanceTimersByTime(100))
  expect(result.current.hoveredId).toBeNull()
  act(() => vi.advanceTimersByTime(200))
  expect(result.current.hoveredId).toBeNull()
})

it('settles the followed target on content handoff and dismisses on scroll', () => {
  const { result } = renderHook(useSidebarHoverPreview)
  act(() => result.current.beginHover('first', first, true))
  act(() => result.current.beginHover('second', second))
  act(() => result.current.endHover('second'))
  act(() => result.current.enterHoverContent())
  act(() => vi.advanceTimersByTime(300))
  expect(result.current.hoveredId).toBe('second')
  expect(result.current.dataReadyId).toBe('second')
  act(() => result.current.dismissHoverForScroll())
  act(() => result.current.beginHover('second', second))
  act(() => vi.advanceTimersByTime(200))
  expect(result.current.hoveredId).toBeNull()
})

it('does not restart intent on pointer moves within one target', () => {
  const { result } = renderHook(useSidebarHoverPreview)
  act(() => result.current.beginHover('first', first, true))
  act(() => result.current.beginHover('second', second))
  for (let index = 0; index < 19; index++) {
    act(() => vi.advanceTimersByTime(10))
    act(() => result.current.beginHover('second', second))
  }
  expect(result.current.dataReadyId).toBe('first')
  act(() => vi.advanceTimersByTime(10))
  expect(result.current.dataReadyId).toBe('second')
})
