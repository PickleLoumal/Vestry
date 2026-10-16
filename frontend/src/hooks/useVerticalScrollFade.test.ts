import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useVerticalScrollFade } from './useVerticalScrollFade'

function scrollContainer(height = 100, contentHeight = 300) {
  const element = document.createElement('div')
  Object.defineProperties(element, {
    clientHeight: { configurable: true, value: height },
    scrollHeight: { configurable: true, value: contentHeight },
  })
  return element
}

describe('useVerticalScrollFade', () => {
  it('reveals the edge at the boundary and grows the fade with hidden content', () => {
    const element = scrollContainer()
    const ref = { current: element }
    const { result } = renderHook(() => useVerticalScrollFade(ref))
    expect(result.current.style).toMatchObject({ '--top-fade': '0px' })

    element.scrollTop = 2
    act(() => result.current.sync())
    expect(result.current.style).toMatchObject({ '--top-fade': 'min(2px, 1.5rem)' })

    element.scrollTop = 198
    act(() => result.current.sync())
    expect(result.current.style).toMatchObject({ '--bottom-fade': 'min(2px, 1.5rem)' })

    element.scrollTop = 200
    act(() => result.current.sync())
    expect(result.current.style).toMatchObject({ '--bottom-fade': '0px' })
  })

  it('keeps short panels readable, clears disabled fades and handles content shrinking', () => {
    const element = scrollContainer(20, 100)
    element.scrollTop = 40
    const ref = { current: element }
    const { result, rerender } = renderHook(({ enabled }) => useVerticalScrollFade(ref, enabled), {
      initialProps: { enabled: true },
    })
    expect(result.current.style).toMatchObject({
      '--top-fade': 'min(10px, 1.5rem)',
      '--bottom-fade': 'min(10px, 1.5rem)',
    })
    rerender({ enabled: false })
    expect(result.current.style).toMatchObject({ '--top-fade': '0px', '--bottom-fade': '0px' })

    element.scrollTop = 0
    Object.defineProperty(element, 'scrollHeight', { value: 20 })
    rerender({ enabled: true })
    expect(result.current.style).toMatchObject({ '--top-fade': '0px', '--bottom-fade': '0px' })
  })
})
