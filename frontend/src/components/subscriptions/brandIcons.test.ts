import { describe, expect, it } from 'vitest'
import {
  getAppStoreAppId,
  getSubscriptionAppStoreSourceUrl,
  getSubscriptionBrandDomain,
  getSubscriptionBrandIconUrl,
  resolveSubscriptionIconPresentation,
} from './brandIcons'

describe('subscription brand icons', () => {
  it('maps known subscription names to brand domains', () => {
    expect(getSubscriptionBrandDomain('Codex')).toBe('openai.com')
    expect(getSubscriptionBrandDomain('Google One')).toBe('one.google.com')
    expect(getSubscriptionBrandDomain('YouTube Premium')).toBe('youtube.com')
    expect(getSubscriptionBrandDomain('Claude Max')).toBe('claude.ai')
    expect(getSubscriptionBrandDomain('Disney+')).toBe('disneyplus.com')
  })

  it('matches known brands inside longer names', () => {
    expect(getSubscriptionBrandDomain('OpenAI API credits')).toBe('openai.com')
    expect(getSubscriptionBrandDomain('Figma Professional')).toBe('figma.com')
    expect(getSubscriptionBrandDomain('AMZN Prime Membership')).toBeNull()
    expect(getSubscriptionBrandDomain('Amazon Prime Membership')).toBe('amazon.com')
  })

  it('resolves domains and links directly when present', () => {
    expect(getSubscriptionBrandDomain('https://www.nytimes.com/subscription')).toBe('nytimes.com')
    expect(getSubscriptionBrandDomain('Readwise reader.readwise.io')).toBe('reader.readwise.io')
    expect(getSubscriptionBrandDomain('Custom service', 'https://example.com/app')).toBe(
      'example.com'
    )
  })

  it('extracts App Store app ids without treating the App Store as the brand icon', () => {
    const sourceUrl = 'https://apps.apple.com/us/app/chatgpt/id6448311069'

    expect(getAppStoreAppId(sourceUrl)).toBe('6448311069')
    expect(getSubscriptionBrandIconUrl('ChatGPT', sourceUrl)).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/chatgpt.svg'
    )
  })

  it('routes Spotify through its canonical App Store artwork', () => {
    const spotifyAppStoreUrl =
      'https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580'

    expect(getSubscriptionAppStoreSourceUrl('Spotify Premium')).toBe(spotifyAppStoreUrl)
    expect(getSubscriptionAppStoreSourceUrl('Music', 'https://spotify.com/account')).toBe(
      spotifyAppStoreUrl
    )
    expect(getSubscriptionBrandIconUrl('Spotify Premium')).toBeNull()
    expect(resolveSubscriptionIconPresentation({ name: 'Spotify Premium' })).toBe('native-app-icon')
  })

  it('uses explicit icon identity instead of inspecting image contents', () => {
    expect(
      resolveSubscriptionIconPresentation({
        name: 'Custom app',
        iconSource: 'app_store',
      })
    ).toBe('native-app-icon')
    expect(
      resolveSubscriptionIconPresentation({
        name: 'Linear',
        iconSource: 'favicon',
      })
    ).toBe('logo')
  })

  it('does not match brand aliases across unrelated words', () => {
    expect(getSubscriptionBrandDomain('Pineapple storage')).toBeNull()
    expect(getSubscriptionBrandDomain('Maximum fitness')).toBeNull()
  })

  it('returns curated dashboard icons for known brands', () => {
    expect(getSubscriptionBrandIconUrl('Codex')).toBe(
      'https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/codex-color.svg'
    )
    expect(getSubscriptionBrandIconUrl('Uber One')).toBeNull()
    expect(getSubscriptionAppStoreSourceUrl('Uber One')).toBe(
      'https://apps.apple.com/us/app/uber-request-a-ride/id368677368'
    )
    for (const name of ['Apple Music', 'applemusic']) {
      expect(getSubscriptionBrandIconUrl(name)).toBeNull()
      expect(getSubscriptionAppStoreSourceUrl(name)).toBe(
        'https://apps.apple.com/us/app/apple-music/id1108187390'
      )
    }
    expect(getSubscriptionBrandIconUrl('Google One')).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/google-one.svg'
    )
    expect(getSubscriptionBrandIconUrl('Netflix')).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/netflix.svg'
    )
    expect(getSubscriptionBrandIconUrl('YouTube Premium')).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/youtube.svg'
    )
    expect(getSubscriptionBrandIconUrl('iCloud Storage')).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/icloud.svg'
    )
    expect(getSubscriptionBrandIconUrl('HBO Max')).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/hbo.svg'
    )
    expect(getSubscriptionBrandIconUrl('Unknown local service')).toBeNull()
  })

  it('prefers explicit curated names before source URL domains', () => {
    expect(getSubscriptionBrandIconUrl('Codex', 'https://chatgpt.com/codex')).toBe(
      'https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/codex-color.svg'
    )
    expect(
      getSubscriptionBrandIconUrl('Codex', 'https://apps.apple.com/us/app/chatgpt/id6448311069')
    ).toBe('https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/codex-color.svg')
  })

  it('uses curated source URL domains when the name is generic', () => {
    expect(getSubscriptionBrandIconUrl('Video', 'https://www.netflix.com/account')).toBe(
      'https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/svg/netflix.svg'
    )
  })

  it('falls back to source URL favicons for unknown brands', () => {
    expect(getSubscriptionBrandIconUrl('Custom service', 'https://example.com/app')).toBe(
      'https://www.google.com/s2/favicons?domain=example.com&sz=64'
    )
  })
})
