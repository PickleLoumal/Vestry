import { fireEvent, render, screen, waitFor } from '@testing-library/react'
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
  it.each(['size-5', 'size-6', 'size-12'])(
    'owns the same glass surface and proportional mask at %s',
    (sizeClass) => {
      const { container } = render(
        <SubscriptionBrandMark name="Apple Music" className={`${sizeClass} rounded-2xl`} />
      )
      expect(container.firstElementChild).toHaveClass(
        sizeClass,
        'vestry-fluid-label',
        'subscription-glass-brand',
        'rounded-[33.333%]'
      )
      expect(container.firstElementChild).not.toHaveClass('rounded-2xl')
    }
  )

  it('gives transparent glass logos a substrate without stretching the artwork', () => {
    const { container } = render(<SubscriptionBrandMark name="Netflix" size="sm" />)
    expect(container.firstElementChild).toHaveClass(
      'subscription-glass-brand',
      'vestry-fluid-label',
      'size-6'
    )
    expect(container.firstElementChild).toHaveStyle({
      backgroundColor: 'rgba(244, 247, 249, 0.85)',
    })
    expect(container.querySelector('img')).toHaveClass('object-contain')
  })

  beforeEach(() => {
    appStoreArtworkMocks.getCached.mockReset().mockReturnValue(null)
    appStoreArtworkMocks.lookup.mockReset().mockResolvedValue(null)
  })

  it('renders App Store artwork full bleed in the shared rounded tile', () => {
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
    expect(mark).toHaveAttribute('data-icon-presentation', 'native-app-icon')
    expect(mark?.className).toContain('rounded-[33.333%]')
    expect(mark?.className).not.toContain('shadow-')
  })

  it('keeps logo marks contained in the shared rounded tile', () => {
    const { container } = render(<SubscriptionBrandMark name="Linear" size="lg" />)
    const img = container.querySelector('img')
    const mark = container.firstElementChild

    expect(img).not.toBeNull()
    expect(img).toHaveClass('object-contain')
    expect(img).toHaveClass('p-1.5')
    expect(mark).toHaveAttribute('data-icon-presentation', 'logo')
    expect(mark?.className).toContain('rounded-[33.333%]')
    expect(mark).toHaveStyle({ backgroundColor: 'rgba(244, 247, 249, 0.85)' })
  })

  it('uses the shared logo tile radius for monogram fallbacks', () => {
    const { container } = render(<SubscriptionBrandMark name="RIZE" size="lg" />)
    const mark = container.firstElementChild

    expect(container.querySelector('img')).toBeNull()
    expect(mark).toHaveAttribute('data-icon-presentation', 'monogram')
    expect(mark?.className).toContain('rounded-[33.333%]')
    expect(mark?.textContent).toMatch(/^[A-Z]{1,2}$/)
  })

  it('does not full-bleed a dashboard logo just because the link is App Store', () => {
    const { container } = render(
      <SubscriptionBrandMark
        name="Apple Creator Studio"
        sourceUrl="https://apps.apple.com/cn/app/final-cut-camera/id6473756534"
        size="lg"
      />
    )
    const img = container.querySelector('img')
    const mark = container.firstElementChild

    // Until mzstatic artwork resolves, the apple dashboard SVG must stay logo-treated.
    expect(img).toHaveClass('object-contain')
    expect(mark).toHaveAttribute('data-icon-presentation', 'logo')
    expect(mark?.className).toContain('rounded-[33.333%]')
  })

  it('looks up App Store artwork for App Store links and switches to native chrome', async () => {
    const nativeArtwork =
      'https://is1-ssl.mzstatic.com/image/thumb/creator-studio.jpg/128x128bb.jpg'
    appStoreArtworkMocks.lookup.mockResolvedValue(nativeArtwork)

    const { container } = render(
      <SubscriptionBrandMark
        name="Apple Creator Studio"
        sourceUrl="https://apps.apple.com/cn/app/final-cut-camera/id6473756534"
        size="lg"
      />
    )

    await waitFor(() =>
      expect(container.querySelector('img')).toHaveAttribute('src', nativeArtwork)
    )
    expect(appStoreArtworkMocks.lookup).toHaveBeenCalledWith(
      'https://apps.apple.com/cn/app/final-cut-camera/id6473756534'
    )
    const mark = container.firstElementChild
    expect(container.querySelector('img')).toHaveClass('object-cover')
    expect(mark).toHaveAttribute('data-icon-presentation', 'native-app-icon')
    expect(mark?.className).toContain('rounded-[33.333%]')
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
    expect(container.firstElementChild).toHaveAttribute('data-icon-presentation', 'native-app-icon')
  })
})

it('uses the caller fallback when artwork is missing or fails to load', () => {
  const fallback = <span>Default subscription icon</span>
  const { container, rerender } = render(
    <SubscriptionBrandMark name="Unknown service xyz" fallback={fallback} />
  )
  expect(screen.getByText('Default subscription icon')).toBeInTheDocument()
  rerender(
    <SubscriptionBrandMark
      name="Unknown service xyz"
      iconUrl="https://example.test/logo.png"
      fallback={fallback}
    />
  )
  expect(container.querySelector('img')).not.toBeNull()
  fireEvent.error(container.querySelector('img')!)
  expect(screen.getByText('Default subscription icon')).toBeInTheDocument()
})
