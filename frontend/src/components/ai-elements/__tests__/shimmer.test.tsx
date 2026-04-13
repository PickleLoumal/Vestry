import { describe, expect, it } from 'vitest'

import { computeShimmerSpread } from '../shimmer'

describe('computeShimmerSpread', () => {
  it('keeps short labels proportional', () => {
    expect(computeShimmerSpread('Thinking', 2)).toBe(16)
  })

  it('caps spread for long summary labels', () => {
    expect(
      computeShimmerSpread(
        'Ledger habit: 1/1 similar rows used account 汇丰One(3197); category 餐饮 (1 hits). Strong default.',
        2
      )
    ).toBe(72)
  })
})
