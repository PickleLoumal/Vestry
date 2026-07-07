import { describe, expect, it } from 'vitest'
import { normalizeMemoryMarkdown } from '../memoryMarkdown'

describe('normalizeMemoryMarkdown', () => {
  it('preserves existing bold section labels while restoring paragraph breaks', () => {
    expect(
      normalizeMemoryMarkdown(
        '用户有频繁外出就餐的习惯，近期倾向外食。 **Why:** 观察到多次餐饮支出记录。 **How to apply:** 后续预算分析中单独考虑外食。'
      )
    ).toBe(
      '用户有频繁外出就餐的习惯，近期倾向外食。\n\n**Why:** 观察到多次餐饮支出记录。\n\n**How to apply:** 后续预算分析中单独考虑外食。'
    )
  })

  it('normalizes plain section labels to bold markdown labels', () => {
    expect(
      normalizeMemoryMarkdown(
        'Conservative investor. Why: Better downside protection. How to apply: Use cautious assumptions.'
      )
    ).toBe(
      'Conservative investor.\n\n**Why:** Better downside protection.\n\n**How to apply:** Use cautious assumptions.'
    )
  })
})
