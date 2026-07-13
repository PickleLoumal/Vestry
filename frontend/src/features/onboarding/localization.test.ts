import { describe, expect, it } from 'vitest'
import { ONBOARDING_LOCALES, detectOnboardingLocale, onboardingCopy } from './localization'

describe('onboarding localization', () => {
  it('offers the nine supported onboarding locales', () => {
    expect(ONBOARDING_LOCALES.map((locale) => locale.value)).toEqual([
      'en',
      'zh-Hans',
      'zh-Hant',
      'es',
      'fr',
      'de',
      'pt',
      'ja',
      'ko',
    ])
  })

  it('detects supported browser languages and falls back to English', () => {
    expect(detectOnboardingLocale('zh-HK')).toBe('zh-Hant')
    expect(detectOnboardingLocale('zh-CN')).toBe('zh-Hans')
    expect(detectOnboardingLocale('fr-CA')).toBe('fr')
    expect(detectOnboardingLocale('xx-Unknown')).toBe('en')
  })

  it('localizes the intro and ghost text', () => {
    const copy = onboardingCopy('zh-Hans')
    expect(copy.intro).toContain('你好，我是 Vestry，你的私人理财顾问')
    expect(copy.placeholder).toBe('我叫 Jacky，23 岁，男，学生')
  })
})
