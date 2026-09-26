import { describe, expect, it } from 'vitest'
import { GetAiUsageAiUsageGetQueryParams } from './generated/zod'

describe('generated API validators', () => {
  it('loads with the installed runtime and validates ISO dates', () => {
    expect(GetAiUsageAiUsageGetQueryParams.safeParse({ start_date: '2026-09-20' }).success).toBe(true)
    expect(GetAiUsageAiUsageGetQueryParams.safeParse({ start_date: '2026-02-30' }).success).toBe(false)
  })
})
