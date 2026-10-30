import { describe, expect, it } from 'vitest'
import { z } from 'zod'
import * as schemas from './generated/zod'

describe('generated Zod module initialization', () => {
  it('rejects oversized bounded collections before validating their elements', () => {
    let visited = 0
    const schema = z
      .array(
        z.string().refine(() => {
          visited++
          return true
        })
      )
      .max(3)
    const result = schema.safeParse(Array(100).fill('value'))
    expect(result.success).toBe(false)
    expect(visited).toBe(0)
    if (!result.success) {
      expect(result.error.issues).toEqual([expect.objectContaining({ code: 'too_big' })])
    }
  })

  it('initializes strict token limits before schemas reference them', () => {
    expect(schemas.getAiUsageAiUsageGetResponseMonthlyTokenLimitExclusiveMin).toBe(0)
    expect(schemas.getAiTokenTotalsAiUsageTokensGetResponseMonthlyTokenLimitExclusiveMin).toBe(0)
  })
})
