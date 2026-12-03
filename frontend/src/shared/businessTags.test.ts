import { describe, expect, it } from 'vitest'
import { BUDGET_TAGS, mergeFormTagsForUpdate, resolveFormTagFromTags, shortBusinessTagLabel } from './businessTags'

describe('budget tags', () => {
  it('uses canonical choices for display, and preserves unrelated user labels', () => {
    expect(BUDGET_TAGS.map(shortBusinessTagLabel)).toEqual(['Fixed', 'Daily', 'Unexpected'])
    expect(shortBusinessTagLabel('Trip')).toBe('Trip')
    expect(resolveFormTagFromTags(['Trip'])).toBe('')
    expect(resolveFormTagFromTags(['Trip', 'Daily Expenses'])).toBe('Daily Expenses')
    expect(mergeFormTagsForUpdate(['Trip', 'Daily Expenses'], 'Fixed Expenses')).toEqual(['Trip', 'Fixed Expenses'])
  })
})
