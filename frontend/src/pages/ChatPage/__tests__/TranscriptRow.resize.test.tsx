import { setAppSidebarResizing } from '@/components/layout/appSidebarResizeLifecycle'
import { render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TranscriptRow } from '../TranscriptRow'
import type { ChatMessage } from '../types'

describe('TranscriptRow sidebar resize measurements', () => {
  afterEach(() => {
    setAppSidebarResizing(false)
    vi.restoreAllMocks()
  })

  it('defers overflow layout reads until sidebar resizing ends', () => {
    let resizeCallback: ResizeObserverCallback | null = null
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          resizeCallback = callback
        }
        observe() {}
        disconnect() {}
      }
    )

    const scrollHeight = vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get')
    scrollHeight.mockReturnValue(320)

    render(
      <TranscriptRow msg={{ id: 1, role: 'user', content: 'A long message' } as ChatMessage} />
    )
    expect(scrollHeight).toHaveBeenCalledTimes(1)

    setAppSidebarResizing(true)
    resizeCallback?.([] as unknown as ResizeObserverEntry[], {} as ResizeObserver)
    expect(scrollHeight).toHaveBeenCalledTimes(1)

    setAppSidebarResizing(false)
    expect(scrollHeight).toHaveBeenCalledTimes(2)
  })
})
