import '@testing-library/jest-dom/vitest'
import { setActiveProfileTimezone } from '@/shared/profileTimezone'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

setActiveProfileTimezone('Asia/Hong_Kong')

afterEach(() => {
  cleanup()
})

if (!HTMLElement.prototype.scrollIntoView) {
  HTMLElement.prototype.scrollIntoView = vi.fn()
}

if (!Element.prototype.scrollTo) {
  Element.prototype.scrollTo = vi.fn()
}

if (!HTMLElement.prototype.hasPointerCapture) {
  Object.defineProperty(HTMLElement.prototype, 'hasPointerCapture', {
    configurable: true,
    value: () => false,
  })
}

// Radix UI primitives (Select, Popover, etc.) read element sizes via
// ResizeObserver, which jsdom doesn't ship. The minimal stub below is
// enough for them to mount under tests.
if (typeof globalThis.ResizeObserver === 'undefined') {
  class ResizeObserverStub {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver
}

if (!globalThis.crypto) {
  Object.defineProperty(globalThis, 'crypto', {
    value: {
      randomUUID: () => 'test-session-id',
    },
    configurable: true,
  })
} else if (!globalThis.crypto.randomUUID) {
  Object.defineProperty(globalThis.crypto, 'randomUUID', {
    value: () => 'test-session-id',
    configurable: true,
  })
}
