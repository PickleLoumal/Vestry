import { describe, expect, it } from 'vitest'

import { INSTALLMENT_TENOR_OPTIONS, deriveFeeAllocationPreview } from './installmentPolicy'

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
})
