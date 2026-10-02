import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { usePrefersReducedMotion } from '../usePrefersReducedMotion'

afterEach(() => vi.unstubAllGlobals())

describe('usePrefersReducedMotion', () => {
  it('responds to system preference changes while mounted', () => {
    let matches = false
    const events = new EventTarget()
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({
        get matches() {
          return matches
        },
        addEventListener: events.addEventListener.bind(events),
        removeEventListener: events.removeEventListener.bind(events),
      }))
    )
    const { result } = renderHook(() => usePrefersReducedMotion())
    expect(result.current).toBe(false)
    act(() => {
      matches = true
      events.dispatchEvent(new Event('change'))
    })
    expect(result.current).toBe(true)
    act(() => {
      matches = false
      events.dispatchEvent(new Event('change'))
    })
    expect(result.current).toBe(false)
  })

  it('works in environments without media-query support', () => {
    vi.stubGlobal('matchMedia', undefined)
    expect(renderHook(() => usePrefersReducedMotion()).result.current).toBe(false)
  })
})
