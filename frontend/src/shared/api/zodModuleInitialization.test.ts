import { describe, expect, it } from 'vitest'
import * as schemas from './generated/zod'

describe('generated Zod module initialization', () => {
  it('initializes strict token limits before schemas reference them', () => {
    expect(schemas.getAiUsageAiUsageGetResponseMonthlyTokenLimitExclusiveMin).toBe(0)
    expect(schemas.getAiTokenTotalsAiUsageTokensGetResponseMonthlyTokenLimitExclusiveMin).toBe(0)
  })
})
