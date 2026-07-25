import { describe, expect, it } from 'vitest'

import { inferCardNetwork, resolveCardNetwork } from './cardNetwork'

describe('cardNetwork', () => {
  it('infers UnionPay from English and Chinese account names', () => {
    expect(inferCardNetwork('BOC UnionPay Platinum')).toBe('unionpay')
    expect(inferCardNetwork('中银银联信用卡')).toBe('unionpay')
    expect(inferCardNetwork('中銀銀聯信用卡')).toBe('unionpay')
  })

  it('infers Amex and JCB from account names', () => {
    expect(inferCardNetwork('Amex Platinum')).toBe('amex')
    expect(inferCardNetwork('American Express Gold')).toBe('amex')
    expect(inferCardNetwork('美国运通信用卡')).toBe('amex')
    expect(inferCardNetwork('SMBC JCB')).toBe('jcb')
  })

  it('prefers persisted UnionPay network over name heuristics', () => {
    expect(resolveCardNetwork('unionpay', 'HSBC Visa')).toBe('unionpay')
  })

  it('resolves persisted Amex and JCB networks', () => {
    expect(resolveCardNetwork('amex', 'Cash')).toBe('amex')
    expect(resolveCardNetwork('jcb', 'Cash')).toBe('jcb')
  })

  it('treats persisted network data as authoritative', () => {
    expect(resolveCardNetwork('visa', 'Amex Platinum')).toBe('visa')
  })
})
