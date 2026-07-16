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

  it('uses the short welcome introduction in every supported language', () => {
    expect(
      Object.fromEntries(
        ONBOARDING_LOCALES.map(({ value }) => [value, onboardingCopy(value).intro])
      )
    ).toEqual({
      en: 'Welcome to Vestry, your personal financial advisor.',
      'zh-Hans': '欢迎来到 Vestry，你的私人理财顾问',
      'zh-Hant': '歡迎來到 Vestry，你的私人理財顧問',
      es: 'Te damos la bienvenida a Vestry, tu asesor financiero personal.',
      fr: 'Bienvenue chez Vestry, votre conseiller financier personnel.',
      de: 'Willkommen bei Vestry, deinem persönlichen Finanzberater.',
      pt: 'Boas-vindas à Vestry, sua consultora financeira pessoal.',
      ja: 'あなた専属のファイナンシャルアドバイザー、Vestryへようこそ。',
      ko: '개인 재무 상담가 Vestry에 오신 것을 환영합니다.',
    })
  })

  it('localizes the onboarding ghost text', () => {
    const placeholders = ONBOARDING_LOCALES.map(({ value }) => onboardingCopy(value).placeholder)

    expect(onboardingCopy('zh-Hans').placeholder).toBe('和我对话，完善表单…')
    expect(placeholders.every((placeholder) => placeholder.length > 0)).toBe(true)
    expect(placeholders.every((placeholder) => !placeholder.includes('Jacky'))).toBe(true)
  })

  it('describes the full guided profile structure in the chat guide', () => {
    expect(onboardingCopy('zh-Hans').chatGuide).toContain('现金流基线、个人资料、账户、分类和预算')
    expect(onboardingCopy('zh-Hans').chatGuide).toContain('我该如何称呼你，你的常用货币是什么？')
    expect(
      ONBOARDING_LOCALES.every(({ value }) => onboardingCopy(value).chatGuide.length > 0)
    ).toBe(true)
  })
})
