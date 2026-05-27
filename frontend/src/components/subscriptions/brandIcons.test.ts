import { describe, expect, it } from 'vitest'
import {
  getAppStoreAppId,
  getSubscriptionBrandDomain,
  getSubscriptionBrandIconUrl,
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
    expect(getSubscriptionBrandIconUrl('ChatGPT', sourceUrl)).toBeNull()
  })

  it('does not match brand aliases across unrelated words', () => {
    expect(getSubscriptionBrandDomain('Pineapple storage')).toBeNull()
    expect(getSubscriptionBrandDomain('Maximum fitness')).toBeNull()
  })

  it('returns a favicon URL only for known brands', () => {
    expect(getSubscriptionBrandIconUrl('Google One')).toBe(
      'https://www.google.com/s2/favicons?domain=one.google.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('Netflix')).toBe(
      'https://www.google.com/s2/favicons?domain=netflix.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('YouTube Premium')).toBe(
      'https://www.google.com/s2/favicons?domain=youtube.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('Codex')).toBe(
      'https://www.google.com/s2/favicons?domain=openai.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('iCloud Storage')).toBe(
      'https://www.google.com/s2/favicons?domain=icloud.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('HBO Max')).toBe(
      'https://www.google.com/s2/favicons?domain=hbomax.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('Unknown local service')).toBeNull()
  })

  it('prefers source URL domains before alias favicon domains', () => {
    expect(getSubscriptionBrandIconUrl('Video', 'https://www.netflix.com/account')).toBe(
      'https://www.google.com/s2/favicons?domain=netflix.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('Custom service', 'https://example.com/app')).toBe(
      'https://www.google.com/s2/favicons?domain=example.com&sz=64'
    )
  })
})
