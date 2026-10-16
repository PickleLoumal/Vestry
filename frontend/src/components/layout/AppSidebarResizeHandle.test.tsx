import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AppSidebarResizeHandle } from './AppSidebarResizeHandle'
function pointer(node: EventTarget, type: string, x: number, id = 1) {
  const event = new Event(type, { bubbles: true, cancelable: true })
  Object.assign(event, { clientX: x, pointerId: id, button: 0 })
  fireEvent(node, event)
}
function setup() {
  const setSize = vi.fn()
  const end = vi.fn()
  render(
    <AppSidebarResizeHandle
      ariaLabel="Resize panes"
      minimumSize={200}
      maximumSize={800}
      defaultSize={400}
      getCurrentSize={() => 400}
      setSize={setSize}
      onResizeEnd={end}
    />
  )
  return { handle: screen.getByRole('separator'), setSize, end }
}
describe('pane resize intent and cancellation', () => {
  it('does not resize or commit a click with 3px jitter', () => {
    const { handle, setSize, end } = setup()
    pointer(handle, 'pointerdown', 100)
    pointer(window, 'pointermove', 103)
    pointer(window, 'pointerup', 103)
    expect(setSize).not.toHaveBeenCalled()
    expect(end).not.toHaveBeenCalled()
  })
  it('cancels an active drag before outer Escape actions and does not later commit', () => {
    const { handle, setSize, end } = setup()
    const outer = vi.fn()
    window.addEventListener('keydown', outer)
    try {
      pointer(handle, 'pointerdown', 100)
      pointer(window, 'pointermove', 140)
      expect(setSize).toHaveBeenLastCalledWith(440)
      fireEvent.keyDown(window, { key: 'Escape' })
      expect(setSize).toHaveBeenLastCalledWith(400)
      expect(outer).not.toHaveBeenCalled()
      pointer(window, 'pointerup', 140)
      expect(end).not.toHaveBeenCalled()
      fireEvent.keyDown(window, { key: 'Escape' })
      expect(outer).toHaveBeenCalledOnce()
    } finally {
      window.removeEventListener('keydown', outer)
    }
  })
  it('rolls back pointer cancellation, ignores another pointer, and preserves double-click reset', () => {
    const { handle, setSize, end } = setup()
    pointer(handle, 'pointerdown', 100)
    pointer(window, 'pointermove', 180, 2)
    expect(setSize).not.toHaveBeenCalled()
    pointer(window, 'pointermove', 140)
    pointer(window, 'pointercancel', 140)
    expect(setSize).toHaveBeenLastCalledWith(400)
    expect(end).not.toHaveBeenCalled()
    fireEvent.click(handle, { detail: 2 })
    expect(end).toHaveBeenCalledExactlyOnceWith(400)
  })
})
