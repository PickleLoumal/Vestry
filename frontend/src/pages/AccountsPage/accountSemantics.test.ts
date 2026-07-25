import { describe, expect, it } from 'vitest'

import { normalizeOpeningBalanceForAccountType } from './accountSemantics'

describe('account opening-balance semantics', () => {
  it('stores every liability amount owed as a negative balance', () => {
    expect(normalizeOpeningBalanceForAccountType('liability', 5000)).toBe(-5000)
    expect(normalizeOpeningBalanceForAccountType('liability', -5000)).toBe(-5000)
    expect(normalizeOpeningBalanceForAccountType('credit_card', 5000)).toBe(-5000)
    expect(normalizeOpeningBalanceForAccountType('credit_card', -5000)).toBe(-5000)
  })

  it('preserves asset balance signs', () => {
    expect(normalizeOpeningBalanceForAccountType('asset', 5000)).toBe(5000)
    expect(normalizeOpeningBalanceForAccountType('asset', -500)).toBe(-500)
  })
})
