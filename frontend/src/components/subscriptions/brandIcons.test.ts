import { describe, expect, it } from 'vitest'
import { getSubscriptionBrandDomain, getSubscriptionBrandIconUrl } from './brandIcons'

describe('subscription brand icons', () => {
  it('maps known subscription names to brand domains', () => {
    expect(getSubscriptionBrandDomain('Codex')).toBe('openai.com')
    expect(getSubscriptionBrandDomain('Google One')).toBe('one.google.com')
    expect(getSubscriptionBrandDomain('YouTube Premium')).toBe('youtube.com')
  })

  it('matches known brands inside longer names', () => {
    expect(getSubscriptionBrandDomain('OpenAI API credits')).toBe('openai.com')
    expect(getSubscriptionBrandDomain('Figma Professional')).toBe('figma.com')
  })

  it('returns a favicon URL only for known brands', () => {
    expect(getSubscriptionBrandIconUrl('Google One')).toBe(
      'https://www.google.com/s2/favicons?domain=one.google.com&sz=64'
    )
    expect(getSubscriptionBrandIconUrl('Unknown local service')).toBeNull()
  })
})
