import { render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import { clearSubscriptionIconPresentationCacheForTest } from './iconPresentation'

const ORIGINAL_FETCH = globalThis.fetch

const NATIVE_APP_ICON_SVG = `<svg viewBox="0 0 2406 2406">
  <path d="M1 578.4C1 259.5 259.5 1 578.4 1h1249.1c319 0 577.5 258.5 577.5 577.4V2406H578.4C259.5 2406 1 2147.5 1 1828.6V578.4z" fill="#74aa9c"/>
  <path d="M1107.3 299.1c-197.999 0-373.9 127.3-435.2 315.3" fill="#fff"/>
</svg>`

const LOGO_MARK_SVG = `<svg viewBox="0 0 100 100">
  <path fill="#222326" d="M1.22541 61.5228c-.2225-.9485.90748-1.5459 1.59638-.857L39.3342 97.1782c.6889.6889.0915 1.8189-.857 1.5964C20.0515 94.4522 5.54779 79.9485 1.22541 61.5228ZM12.6587 18.074c-.3701-.3701-.393-.9637-.0443-1.3541C21.7795 6.45931 35.1114 0 49.9519 0 77.5927 0 100 22.4073 100 50.0481c0 14.8405-6.4593 28.1724-16.7199 37.3375-.3903.3487-.984.3258-1.3542-.0443L12.6587 18.074Z"/>
</svg>`

function mockSvgFetch(svg: string) {
  globalThis.fetch = vi.fn(async () => new Response(svg)) as unknown as typeof globalThis.fetch
}

describe('SubscriptionBrandMark', () => {
  beforeEach(() => {
    clearSubscriptionIconPresentationCacheForTest()
  })

  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('renders detected native app icons without the curated-logo padding', async () => {
    mockSvgFetch(NATIVE_APP_ICON_SVG)

    const { container } = render(<SubscriptionBrandMark name="Apple Music" size="lg" />)
    const img = container.querySelector('img')

    expect(img).not.toBeNull()
    await waitFor(() => expect(img).toHaveClass('object-cover'))
    expect(img).not.toHaveClass('object-contain')
    expect(img).not.toHaveClass('p-1.5')
  })

  it('keeps normal logo marks in the padded curated-logo treatment', async () => {
    mockSvgFetch(LOGO_MARK_SVG)

    const { container } = render(<SubscriptionBrandMark name="Linear" size="lg" />)
    const img = container.querySelector('img')

    expect(img).not.toBeNull()
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled())
    expect(img).toHaveClass('object-contain')
    expect(img).toHaveClass('p-1.5')
  })
})
