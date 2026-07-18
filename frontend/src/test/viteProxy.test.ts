import { describe, expect, it } from 'vitest'
import { collectOpenApiProxyPrefixes } from '../../vite.api-proxy'
import openApiContract from '../shared/api/openapi.json'

describe('Vite API proxy', () => {
  it('derives one proxy key per API root from the backend contract', () => {
    expect(
      collectOpenApiProxyPrefixes([
        '/',
        '/transactions',
        '/transactions/{transaction_id}',
        '/ai/usage',
      ])
    ).toEqual(['/ai', '/transactions'])
  })

  it('includes AI usage through the generated backend contract', () => {
    const prefixes = collectOpenApiProxyPrefixes(Object.keys(openApiContract.paths))

    expect(openApiContract.paths).toHaveProperty('/ai/usage')
    expect(prefixes).toContain('/ai')
  })
})
