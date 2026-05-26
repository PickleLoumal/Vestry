import { describe, expect, it } from 'vitest'
import { getSubscriptionsListUrl } from './api'

describe('subscriptions api', () => {
  it('explicitly requests inactive subscriptions when activeOnly is false', () => {
    expect(getSubscriptionsListUrl(false)).toBe('/subscriptions?active_only=false')
  })

  it('keeps active-only callers on the backend active filter', () => {
    expect(getSubscriptionsListUrl(true)).toBe('/subscriptions?active_only=true')
  })
})
