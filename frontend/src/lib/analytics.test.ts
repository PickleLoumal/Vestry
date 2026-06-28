import { describe, expect, it } from 'vitest'

import { beforeSendAnalyticsEvent, redactAnalyticsUrl } from './analytics'

describe('analytics redaction', () => {
  it('redacts dynamic financial object routes', () => {
    expect(redactAnalyticsUrl('https://vestry.app/accounts/acct_cash?tab=statement')).toBe(
      'https://vestry.app/accounts/[id]'
    )
    expect(redactAnalyticsUrl('/subscriptions/sub_123#history')).toBe('/subscriptions/[id]')
    expect(redactAnalyticsUrl('/memory/dream/runs/run_abc?debug=true')).toBe(
      '/memory/dream/runs/[runId]'
    )
  })

  it('removes query strings and hashes from static routes', () => {
    expect(redactAnalyticsUrl('/login?redirect=/accounts/acct_cash#top')).toBe('/login')
    expect(redactAnalyticsUrl('/quant/bloomberg?symbol=AAPL')).toBe('/quant/bloomberg')
  })

  it('returns sanitized analytics events', () => {
    expect(
      beforeSendAnalyticsEvent({
        type: 'pageview',
        url: '/accounts/04b08b68-1e96-48e6-b927-c31238901caa?token=secret',
      })
    ).toEqual({
      type: 'pageview',
      url: '/accounts/[id]',
    })
  })
})
