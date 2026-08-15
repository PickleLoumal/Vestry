import { getApiBaseUrl } from './runtime'

export const VESTRY_WS_SUBPROTOCOL = 'vestry.v2'

export function apiWebSocketUrl(path: `/${string}`): string {
  const httpBase = getApiBaseUrl()
  const base = httpBase.startsWith('http') ? httpBase : `${window.location.origin}${httpBase}`
  return `${base.replace(/^http/, 'ws')}${path}`
}
