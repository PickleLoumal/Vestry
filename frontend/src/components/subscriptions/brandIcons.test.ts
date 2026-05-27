import { describe, expect, it } from 'vitest'
import { getSubscriptionBrandDomain, getSubscriptionBrandIconUrl } from './brandIcons'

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
  })

  it('does not match brand aliases across unrelated words', () => {
    expect(getSubscriptionBrandDomain('Pineapple storage')).toBeNull()
    expect(getSubscriptionBrandDomain('Maximum fitness')).toBeNull()
  })

  it('returns a favicon URL only for known brands', () => {
    expect(getSubscriptionBrandIconUrl('Google One')).toBe(
      'https://www.google.com/s2/favicons?domain=one.google.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('Unknown local service')).toBeNull()
  })
})
