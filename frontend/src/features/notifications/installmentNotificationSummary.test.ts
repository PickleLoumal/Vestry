import { describe, expect, it } from 'vitest'
import { installmentNotificationSummary } from './installmentNotificationSummary'

const snapshot = (body: string) => ({ title: 'Installment payment posted', body })

describe('installment notification summary', () => {
  it('extracts legacy plan names and event period without repeating the prefix', () => {
    expect(installmentNotificationSummary(snapshot('Installment: 消费分期 (7/12)'))).toEqual({
      title: '消费分期', subtitle: 'Payment 7 of 12 posted', payment: null,
    })
    expect(installmentNotificationSummary(snapshot('Installment: Kyoto/2026 (6/6)')).title).toBe('Kyoto/2026')
  })

  it('extracts modern snapshot amounts while preserving punctuation in the name', () => {
    expect(installmentNotificationSummary(snapshot('Travel · Kyoto (spring) · HKD 1184.57 · 2026-08-16'))).toEqual({
      title: 'Travel · Kyoto (spring)', subtitle: 'Payment posted',
      payment: { amount: 1184.57, currency: 'HKD' },
    })
  })

  it('does not invent progress or an amount for a name-only notification', () => {
    expect(installmentNotificationSummary(snapshot('iPhone 18 购机分期'))).toEqual({
      title: 'iPhone 18 购机分期', subtitle: 'Payment posted', payment: null,
    })
  })

  it('prefers structured event money, including zero, and a meaningful title', () => {
    expect(installmentNotificationSummary({
      ...snapshot('Previous name · HKD 12.50 · 2026-08-16'),
      title: 'Kyoto/2026', payment_amount: 0, payment_currency: 'JPY',
    })).toEqual({ title: 'Kyoto/2026', subtitle: 'Payment posted', payment: { amount: 0, currency: 'JPY' } })
  })

  it('does not claim an invalid period is posted or mistake other name suffixes for progress', () => {
    for (const name of ['Plan (2026)', 'Plan (0/12)', 'Plan (13/12)']) {
      expect(installmentNotificationSummary(snapshot(name))).toEqual({
        title: name, subtitle: 'Payment posted', payment: null,
      })
    }
  })
})
