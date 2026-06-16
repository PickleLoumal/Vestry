import { describe, expect, it } from 'vitest'

import { inferCardNetwork, resolveCardNetwork } from './cardNetwork'

describe('cardNetwork', () => {
  it('infers UnionPay from English and Chinese account names', () => {
    expect(inferCardNetwork('BOC UnionPay Platinum')).toBe('unionpay')
    expect(inferCardNetwork('中银银联信用卡')).toBe('unionpay')
    expect(inferCardNetwork('中銀銀聯信用卡')).toBe('unionpay')
  })

  it('prefers persisted UnionPay network over name heuristics', () => {
    expect(resolveCardNetwork('unionpay', 'HSBC Visa')).toBe('unionpay')
  })
})
