import { describe, expect, it } from 'vitest'
import { getSubscriptionAppStoreLookupUrl, getSubscriptionsListUrl } from './api'

describe('subscriptions api', () => {
  it('explicitly requests inactive subscriptions when activeOnly is false', () => {
    expect(getSubscriptionsListUrl(false)).toBe('/subscriptions?active_only=false')
  })

  it('keeps active-only callers on the backend active filter', () => {
    expect(getSubscriptionsListUrl(true)).toBe('/subscriptions?active_only=true')
  })

  it('builds an encoded App Store lookup URL', () => {
    expect(
      getSubscriptionAppStoreLookupUrl('https://apps.apple.com/us/app/chatgpt/id6448311069')
    ).toBe(
      '/subscriptions/app-store/lookup?url=https%3A%2F%2Fapps.apple.com%2Fus%2Fapp%2Fchatgpt%2Fid6448311069&country=us'
    )
  })
})
