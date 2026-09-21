import '@testing-library/jest-dom/vitest'
import { setActiveProfileTimezone } from '@/shared/profileTimezone'
import { cleanup } from '@testing-library/react'
import { IDBFactory } from 'fake-indexeddb'
import { afterEach, beforeEach, vi } from 'vitest'
import type {} from 'vitest/jsdom'

// Node's Web Storage globals can shadow jsdom's browser implementation.
// Keep component tests on the same per-window Storage contract as Electron.
for (const name of ['localStorage', 'sessionStorage'] as const) {
  Object.defineProperty(globalThis, name, {
    configurable: true,
    value: jsdom.window[name],
  })
}

setActiveProfileTimezone('Asia/Hong_Kong')

class TestBroadcastChannel extends EventTarget {
  private static readonly channels = new Map<string, Set<TestBroadcastChannel>>()
  onmessage: ((event: MessageEvent) => void) | null = null

  private readonly name: string

  constructor(name: string) {
    super()
    this.name = name
    const channels = TestBroadcastChannel.channels.get(name) ?? new Set()
    channels.add(this)
    TestBroadcastChannel.channels.set(name, channels)
  }

  postMessage(data: unknown): void {
    for (const channel of TestBroadcastChannel.channels.get(this.name) ?? []) {
      if (channel !== this) {
        const event = new MessageEvent('message', { data: structuredClone(data) })
        channel.dispatchEvent(event)
        channel.onmessage?.(event)
      }
    }
  }

  close(): void {
    TestBroadcastChannel.channels.get(this.name)?.delete(this)
  }

  static reset(): void {
    TestBroadcastChannel.channels.clear()
  }
}

class TestLockManager {
  private tails = new Map<string, Promise<void>>()

  request<T>(
    name: string,
    optionsOrCallback: LockOptions | ((lock: Lock | null) => Promise<T> | T),
    maybeCallback?: (lock: Lock | null) => Promise<T> | T
  ): Promise<T> {
    const callback = typeof optionsOrCallback === 'function' ? optionsOrCallback : maybeCallback
    if (!callback) return Promise.reject(new TypeError('Missing lock callback'))
    const options = typeof optionsOrCallback === 'function' ? {} : optionsOrCallback
    if (options.ifAvailable && this.tails.has(name)) return Promise.resolve(callback(null))
    const previous = this.tails.get(name) ?? Promise.resolve()
    const lock = { name, mode: options.mode ?? 'exclusive' } as Lock
    const result = previous.then(
      () => callback(lock),
      () => callback(lock)
    )
    const tail = result.then(
      () => undefined,
      () => undefined
    )
    this.tails.set(name, tail)
    return result.finally(() => {
      if (this.tails.get(name) === tail) this.tails.delete(name)
    })
  }
}

beforeEach(() => {
  TestBroadcastChannel.reset()
  vi.stubGlobal('indexedDB', new IDBFactory())
  vi.stubGlobal('BroadcastChannel', TestBroadcastChannel)
  Object.defineProperty(navigator, 'locks', {
    configurable: true,
    value: new TestLockManager(),
  })
})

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

// Scroll-strip edge sentinels use the browser's IntersectionObserver.
// Individual geometry tests install a controllable observer instead.
if (typeof globalThis.IntersectionObserver === 'undefined') {
  class IntersectionObserverStub {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  globalThis.IntersectionObserver = IntersectionObserverStub as unknown as typeof IntersectionObserver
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
