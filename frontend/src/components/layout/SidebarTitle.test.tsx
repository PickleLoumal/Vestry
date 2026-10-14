import { act, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { SidebarTitle } from './SidebarTitle'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('rechecks real overflow after resizing and releases its observer', () => {
  let width = 100
  let resize: () => void = () => {}
  const disconnect = vi.fn()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        resize = callback
      }
      observe() {}
      disconnect = disconnect
    }
  )
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width)
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(() => 240)
  const onOverflowChange = vi.fn()
  const { unmount } = render(
    <SidebarTitle onOverflowChange={onOverflowChange}>A complete long chat title</SidebarTitle>
  )
  expect(onOverflowChange).toHaveBeenLastCalledWith(true)
  expect(screen.getAllByText('A complete long chat title')).toHaveLength(1)
  act(() => {
    width = 300
    resize()
  })
  expect(onOverflowChange).toHaveBeenLastCalledWith(false)
  unmount()
  expect(disconnect).toHaveBeenCalled()
})

it('rechecks changed text even when the viewport width stays the same', () => {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => 100)
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function (
    this: HTMLElement
  ) {
    return this.textContent === 'Short' ? 40 : 240
  })
  const onOverflowChange = vi.fn()
  const { rerender } = render(
    <SidebarTitle onOverflowChange={onOverflowChange}>Short</SidebarTitle>
  )
  expect(onOverflowChange).toHaveBeenLastCalledWith(false)
  rerender(
    <SidebarTitle onOverflowChange={onOverflowChange}>A newly generated longer title</SidebarTitle>
  )
  expect(onOverflowChange).toHaveBeenLastCalledWith(true)
})

it('observes all marquee layers and ignores hidden row measurements', () => {
  const observed = new Set<Element>()
  let notifyResize: () => void = () => {}
  let width = 180
  let visible = true
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: () => void) { notifyResize = callback }
    observe(element: Element) { observed.add(element) }
    disconnect() { observed.clear() }
  })
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width)
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(240)
  const { container, unmount } = render(<SidebarTitle>A complete long chat title</SidebarTitle>)
  const viewport = container.querySelector('[data-marquee-text]') as HTMLElement
  const track = container.querySelector('.sidebar-title-track') as HTMLElement
  const content = container.querySelector('[data-marquee-content]') as HTMLElement
  Object.defineProperty(viewport, 'checkVisibility', { value: () => visible })
  const clip = container.querySelector('.sidebar-title-clip') as HTMLElement
  expect(observed).toEqual(new Set([viewport, track, content]))
  expect(clip.style.getPropertyValue('--marquee-scroll-distance')).toBe('60px')
  act(() => { width = 124; notifyResize() })
  expect(clip.style.getPropertyValue('--marquee-scroll-distance')).toBe('116px')
  act(() => { visible = false; width = 0; notifyResize() })
  expect(clip.style.getPropertyValue('--marquee-scroll-distance')).toBe('116px')
  act(() => { visible = true; width = 300; notifyResize() })
  expect(viewport).not.toHaveAttribute('data-marquee-overflowing')
  unmount()
  expect(observed.size).toBe(0)
})
