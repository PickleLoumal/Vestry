import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DesktopNavigationControls } from './DesktopNavigationControls'

type NavigationState = {
  canGoBack: boolean
  canGoForward: boolean
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise
  })
  return { promise, resolve }
}

describe('DesktopNavigationControls', () => {
  afterEach(() => {
    Reflect.deleteProperty(window, 'vestryDesktop')
  })

  it('follows native navigation state without letting a stale initial read win', async () => {
    const initialState = deferred<NavigationState>()
    const unsubscribe = vi.fn()
    const goBack = vi.fn(async () => undefined)
    const goForward = vi.fn(async () => undefined)
    let publishState: ((state: NavigationState) => void) | undefined

    Object.defineProperty(window, 'vestryDesktop', {
      configurable: true,
      value: {
        getNavigationState: vi.fn(() => initialState.promise),
        goBack,
        goForward,
        onNavigationStateChanged: vi.fn((callback: (state: NavigationState) => void) => {
          publishState = callback
          return unsubscribe
        }),
      },
    })

    const { unmount } = render(<DesktopNavigationControls />)
    const back = screen.getByRole('button', { name: 'Go back' })
    const forward = screen.getByRole('button', { name: 'Go forward' })

    expect(back).toBeDisabled()
    expect(forward).toBeDisabled()

    act(() => {
      publishState?.({ canGoBack: true, canGoForward: true })
    })

    initialState.resolve({ canGoBack: false, canGoForward: false })
    await waitFor(() => {
      expect(back).toBeEnabled()
      expect(forward).toBeEnabled()
    })

    fireEvent.click(back)
    fireEvent.click(forward)
    expect(goBack).toHaveBeenCalledOnce()
    expect(goForward).toHaveBeenCalledOnce()

    unmount()
    expect(unsubscribe).toHaveBeenCalledOnce()
  })
})
