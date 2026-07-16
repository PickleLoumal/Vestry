import { describe, expect, it } from 'vitest'

import {
  INSTALLMENT_TENOR_OPTIONS,
  advanceInstallmentDateISO,
  currencyInputStep,
  currencyMinorUnits,
  deriveFeeAllocationPreview,
} from './installmentPolicy'

describe('installmentPolicy', () => {
  it('exposes the supported bank-style tenor presets', () => {
    expect(INSTALLMENT_TENOR_OPTIONS).toEqual([3, 6, 12, 24])
  })

  it('derives per-period fee and last-period remainder from fee_total', () => {
    expect(
      deriveFeeAllocationPreview({
        feeMode: 'fee_total',
        installmentsTotal: 3,
        feeTotal: '100',
        feePerPeriod: '',
      })
    ).toEqual({
      derivedFeePerPeriod: 33.33,
      derivedFeeTotal: 100,
      lastPeriodFee: 33.34,
      remainder: 0.01,
    })
  })

  it('derives total fee from fee_per_period when that mode is selected', () => {
    expect(
      deriveFeeAllocationPreview({
        feeMode: 'fee_per_period',
        installmentsTotal: 6,
        feeTotal: '',
        feePerPeriod: '20',
      })
    ).toEqual({
      derivedFeePerPeriod: 20,
      derivedFeeTotal: 120,
      lastPeriodFee: 20,
      remainder: 0,
    })
  })

  it('preserves month-end and leap-day schedule anchors', () => {
    expect(advanceInstallmentDateISO('2026-01-31', 'monthly', 1)).toBe('2026-02-28')
    expect(advanceInstallmentDateISO('2026-01-31', 'monthly', 2)).toBe('2026-03-31')
    expect(advanceInstallmentDateISO('2024-02-29', 'yearly', 4)).toBe('2028-02-29')
  })

  it.each([
    ['JPY', 0, '1', 1],
    ['HKD', 2, '0.01', 0.01],
    ['KWD', 3, '0.001', 0.001],
    ['CLF', 4, '0.0001', 0.0001],
  ] as const)(
    'uses ISO 4217 minor units for %s fee allocation',
    (currency, digits, step, expectedLastFee) => {
      expect(currencyMinorUnits(currency)).toBe(digits)
      expect(currencyInputStep(currency)).toBe(step)
      expect(
        deriveFeeAllocationPreview({
          feeMode: 'fee_total',
          installmentsTotal: 3,
          feeTotal: step,
          feePerPeriod: '',
          currency,
        }).lastPeriodFee
      ).toBe(expectedLastFee)
    }
  )
})
