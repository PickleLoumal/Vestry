import { describe, expect, it } from 'vitest'
import {
  collectDevProxyPrefixes,
  collectOpenApiProxyPrefixes,
  devApiProxyTransportOptions,
  mergeDesktopStartupCookie,
} from '../../vite.api-proxy'
import openApiContract from '../shared/api/openapi.json'

describe('Vite API proxy', () => {
  it('forwards app updates even when the websocket route is absent from OpenAPI', () => {
    expect(collectDevProxyPrefixes([])).toContain('/updates/ws')
    expect(devApiProxyTransportOptions().ws).toBe(true)
  })
  it('forwards websocket upgrades for CSV import streams', () => {
    expect(devApiProxyTransportOptions()).toMatchObject({ ws: true })
  })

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

  it('keeps slash collection roots from swallowing colliding SPA routes', () => {
    const prefixes = collectOpenApiProxyPrefixes(Object.keys(openApiContract.paths))

    expect(openApiContract.paths).toHaveProperty('/accounts/')
    expect(openApiContract.paths).not.toHaveProperty('/accounts')
    expect(prefixes).toContain('/accounts/')
    expect(prefixes).not.toContain('/accounts')
  })

  it('proxies local avatar StaticFiles even though OpenAPI omits /uploads', () => {
    const openApiPrefixes = collectOpenApiProxyPrefixes(Object.keys(openApiContract.paths))
    const devPrefixes = collectDevProxyPrefixes(Object.keys(openApiContract.paths))

    expect(openApiContract.paths).not.toHaveProperty('/uploads')
    expect(openApiPrefixes).not.toContain('/uploads')
    expect(devPrefixes).toContain('/uploads')
  })

  it('adds desktop startup authorization without dropping the browser session', () => {
    const token = 'a'.repeat(43)

    expect(mergeDesktopStartupCookie('vestry_user_session=session-1', token)).toBe(
      `vestry_user_session=session-1; vestry_desktop_startup=${token}`
    )
  })

  it('replaces a stale startup cookie and rejects malformed tokens', () => {
    const token = 'b'.repeat(43)

    expect(
      mergeDesktopStartupCookie(
        'vestry_desktop_startup=stale; vestry_user_session=session-1',
        token
      )
    ).toBe(`vestry_user_session=session-1; vestry_desktop_startup=${token}`)
    expect(mergeDesktopStartupCookie('vestry_user_session=session-1', 'not-a-token')).toBe(
      'vestry_user_session=session-1'
    )
  })
})
