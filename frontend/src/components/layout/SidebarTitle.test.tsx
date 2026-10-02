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
