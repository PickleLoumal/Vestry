import { describe, expect, it } from 'vitest'

import {
  BUSINESS_TAG_FALLBACK,
  longBusinessTagLabel,
  resolveBusinessTagOptions,
  shortBusinessTagLabel,
} from './businessTags'

describe('business tag labels', () => {
  it('uses English labels as the frontend defaults', () => {
    expect(BUSINESS_TAG_FALLBACK).toEqual([
      'Fixed Expenses',
      'Daily Expenses',
      'Unexpected Expenses',
    ])
  })

  it('normalizes demo seed and legacy Chinese aliases to English labels', () => {
    expect(longBusinessTagLabel('fixed')).toBe('Fixed Expenses')
    expect(longBusinessTagLabel('daily')).toBe('Daily Expenses')
    expect(longBusinessTagLabel('exceptional')).toBe('Unexpected Expenses')
    expect(longBusinessTagLabel('固定支出')).toBe('Fixed Expenses')
    expect(longBusinessTagLabel('日常开支')).toBe('Daily Expenses')
    expect(longBusinessTagLabel('意外支出')).toBe('Unexpected Expenses')
  })

  it('renders compact chip labels without the Expenses suffix', () => {
    expect(shortBusinessTagLabel('Fixed Expenses')).toBe('Fixed')
    expect(shortBusinessTagLabel('Daily Expenses')).toBe('Daily')
    expect(shortBusinessTagLabel('Unexpected Expenses')).toBe('Unexpected')
    expect(shortBusinessTagLabel('固定支出')).toBe('Fixed')
    expect(shortBusinessTagLabel('custom-tag')).toBe('custom-tag')
  })

  it('merges API aliases into the English default set', () => {
    expect(
      resolveBusinessTagOptions({
        tags: [
          { tag: 'fixed', count: 3 },
          { tag: '日常开支', count: 2 },
        ],
        total_transactions_with_business_tag: 5,
      })
    ).toEqual(['Fixed Expenses', 'Daily Expenses', 'Unexpected Expenses'])
  })
})
