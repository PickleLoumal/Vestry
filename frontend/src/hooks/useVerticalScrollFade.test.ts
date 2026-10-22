import { act, fireEvent, render, renderHook } from '@testing-library/react'
import { createElement, Profiler, useRef } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { useVerticalScrollFade } from './useVerticalScrollFade'

function scrollContainer(height = 100, contentHeight = 300) {
  const element = document.createElement('div')
  Object.defineProperties(element, {
    clientHeight: { configurable: true, value: height },
    scrollHeight: { configurable: true, value: contentHeight },
  })
  return element
}

function fadeStyle(element: HTMLElement) {
  return Object.fromEntries(
    ['--top-fade', '--bottom-fade'].map((key) => [key, element.style.getPropertyValue(key)])
  )
}

describe('useVerticalScrollFade', () => {
  it('reveals the edge at the boundary and grows the fade with hidden content', () => {
    const element = scrollContainer()
    const ref = { current: element }
    const { result } = renderHook(() => useVerticalScrollFade(ref))
    expect(fadeStyle(element)).toMatchObject({ '--top-fade': '0px' })

    element.scrollTop = 2
    act(() => result.current.sync())
    expect(fadeStyle(element)).toMatchObject({
      '--top-fade': 'min(2px, 1.5rem)',
    })

    element.scrollTop = 198
    act(() => result.current.sync())
    expect(fadeStyle(element)).toMatchObject({
      '--bottom-fade': 'min(2px, 1.5rem)',
    })

    element.scrollTop = 200
    act(() => result.current.sync())
    expect(fadeStyle(element)).toMatchObject({ '--bottom-fade': '0px' })
  })

  it('keeps short panels readable, clears disabled fades and handles content shrinking', () => {
    const element = scrollContainer(20, 100)
    element.scrollTop = 40
    const ref = { current: element }
    const { rerender } = renderHook(({ enabled }) => useVerticalScrollFade(ref, enabled), {
      initialProps: { enabled: true },
    })
    expect(fadeStyle(element)).toMatchObject({
      '--top-fade': 'min(10px, 1.5rem)',
      '--bottom-fade': 'min(10px, 1.5rem)',
    })
    rerender({ enabled: false })
    expect(fadeStyle(element)).toMatchObject({
      '--top-fade': '0px',
      '--bottom-fade': '0px',
    })

    element.scrollTop = 0
    Object.defineProperty(element, 'scrollHeight', { value: 20 })
    rerender({ enabled: true })
    expect(fadeStyle(element)).toMatchObject({
      '--top-fade': '0px',
      '--bottom-fade': '0px',
    })
  })
})

it('does not re-render the owner while scrolling and retains CSS font-relative limits', () => {
  const element = scrollContainer(400, 1000)
  const ref = { current: element }
  const render = vi.fn()
  const { result, rerender } = renderHook(() => {
    render()
    return useVerticalScrollFade(ref)
  })
  render.mockClear()
  for (let scroll = 25; scroll <= 200; scroll++) {
    element.scrollTop = scroll
    act(() => result.current.sync())
  }
  expect(render).not.toHaveBeenCalled()
  expect(fadeStyle(element)).toEqual({
    '--top-fade': 'min(200px, 1.5rem)',
    '--bottom-fade': 'min(200px, 1.5rem)',
  })
  rerender()
  expect(fadeStyle(element)['--top-fade']).toBe('min(200px, 1.5rem)')
})

it('preserves the live mask across parent renders and disabled/enabled transitions', () => {
  const commits = vi.fn()
  function Panel({ enabled }: { enabled: boolean }) {
    const ref = useRef<HTMLDivElement>(null)
    const fade = useVerticalScrollFade(ref, enabled)
    return createElement('div', { ref, style: fade.style, onScroll: fade.sync })
  }
  const panel = (enabled: boolean) =>
    createElement(Profiler, { id: 'fade', onRender: commits }, createElement(Panel, { enabled }))
  const view = render(panel(true))
  const element = view.container.firstElementChild as HTMLElement
  Object.defineProperties(element, { clientHeight: { value: 400 }, scrollHeight: { value: 1000 } })
  commits.mockClear()
  for (const scrollTop of [2, 25, 50, 150, 300])
    fireEvent.scroll(element, { target: { scrollTop } })
  expect(commits).not.toHaveBeenCalled()
  const visible = fadeStyle(element)
  view.rerender(panel(true))
  expect(fadeStyle(element)).toEqual(visible)
  view.rerender(panel(false))
  expect(fadeStyle(element)).toEqual({ '--top-fade': '0px', '--bottom-fade': '0px' })
  view.rerender(panel(true))
  expect(fadeStyle(element)).toEqual(visible)
})
