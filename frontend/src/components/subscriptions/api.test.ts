import { describe, expect, it } from 'vitest'
import {
  getSubscriptionAppStoreLookupUrl,
  getSubscriptionOccurrencesUrl,
  getSubscriptionsListUrl,
  subscriptionOccurrenceItemsSchema,
} from './api'

describe('subscriptions api', () => {
  it('explicitly requests inactive subscriptions when activeOnly is false', () => {
    expect(getSubscriptionsListUrl(false, '2026-08-02')).toBe(
      '/subscriptions?active_only=false&as_of=2026-08-02'
    )
  })

  it('keeps active-only callers on the backend active filter', () => {
    expect(getSubscriptionsListUrl(true, '2026-08-02')).toBe(
      '/subscriptions?active_only=true&as_of=2026-08-02'
    )
  })

  it('builds the canonical occurrence window URL', () => {
    expect(getSubscriptionOccurrencesUrl('2026-08-01', '2026-08-31', '2026-08-02')).toBe(
      '/subscriptions/occurrences?start_date=2026-08-01&end_date=2026-08-31&as_of=2026-08-02&active_only=false'
    )
  })

  it('rejects occurrence response items that are not an array', () => {
    expect(() => subscriptionOccurrenceItemsSchema.parse({ items: {} })).toThrow()
  })

  it('builds an encoded App Store lookup URL', () => {
    expect(
      getSubscriptionAppStoreLookupUrl('https://apps.apple.com/us/app/chatgpt/id6448311069')
    ).toBe(
      '/subscriptions/app-store/lookup?url=https%3A%2F%2Fapps.apple.com%2Fus%2Fapp%2Fchatgpt%2Fid6448311069&country=us'
    )
  })
})
