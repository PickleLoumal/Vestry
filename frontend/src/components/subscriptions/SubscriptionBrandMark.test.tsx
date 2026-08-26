import { render, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SubscriptionBrandMark } from './SubscriptionBrandMark'

const appStoreArtworkMocks = vi.hoisted(() => ({
  getCached: vi.fn<(sourceUrl?: string | null) => string | null>(() => null),
  lookup: vi.fn<(sourceUrl?: string | null) => Promise<string | null>>(async () => null),
}))

vi.mock('./api', () => ({
  getCachedSubscriptionAppStoreArtwork: appStoreArtworkMocks.getCached,
  lookupSubscriptionAppStoreArtworkCached: appStoreArtworkMocks.lookup,
}))

describe('SubscriptionBrandMark', () => {
  beforeEach(() => {
    appStoreArtworkMocks.getCached.mockReset().mockReturnValue(null)
    appStoreArtworkMocks.lookup.mockReset().mockResolvedValue(null)
  })

  it('renders canonical App Store artwork full bleed without tile chrome', () => {
    const { container } = render(
      <SubscriptionBrandMark
        name="Native app"
        iconSource="app_store"
        iconUrl="https://is1-ssl.mzstatic.com/image/thumb/native.jpg"
        size="lg"
      />
    )
    const img = container.querySelector('img')
    const mark = container.firstElementChild

    expect(img).not.toBeNull()
    expect(img).toHaveClass('object-cover')
    expect(img).not.toHaveClass('object-contain')
    expect(img).not.toHaveClass('p-1.5')
    expect(mark?.className).not.toContain('shadow-')
    expect(mark?.className).not.toContain('ring-')
  })

  it('keeps normal logo marks contained without a white tile', () => {
    const { container } = render(<SubscriptionBrandMark name="Linear" size="lg" />)
    const img = container.querySelector('img')
    const mark = container.firstElementChild

    expect(img).not.toBeNull()
    expect(img).toHaveClass('object-contain')
    expect(img).toHaveClass('p-1.5')
    expect(mark).toHaveAttribute('style', expect.stringContaining('background-color: transparent'))
    expect(mark?.className).not.toContain('shadow-')
    expect(mark?.className).not.toContain('ring-')
  })

  it('replaces a stored Spotify logo with native App Store artwork', async () => {
    const nativeArtwork =
      'https://is1-ssl.mzstatic.com/image/thumb/spotify-native.jpg/128x128bb.jpg'
    appStoreArtworkMocks.lookup.mockResolvedValue(nativeArtwork)

    const { container } = render(
      <SubscriptionBrandMark
        name="Spotify Premium"
        size="sm"
        iconUrl="https://cdn.example.com/spotify-generic.svg"
      />
    )

    await waitFor(() =>
      expect(container.querySelector('img')).toHaveAttribute('src', nativeArtwork)
    )
    expect(appStoreArtworkMocks.lookup).toHaveBeenCalledWith(
      'https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580'
    )
    expect(container.querySelector('img')).toHaveClass('object-cover')
  })
})
