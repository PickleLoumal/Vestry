export type CardNetwork = 'visa' | 'mastercard' | 'unionpay' | 'generic'

/** Fallback when `card_network` is missing (older API) or unknown. */
export function inferCardNetwork(name: string): CardNetwork {
  const normalized = name.toLowerCase()
  if (normalized.includes('visa')) return 'visa'
  if (normalized.includes('mastercard') || normalized.includes('master')) return 'mastercard'
  if (
    normalized.includes('unionpay') ||
    normalized.includes('银联') ||
    normalized.includes('銀聯')
  ) {
    return 'unionpay'
  }
  return 'generic'
}

/** Prefer persisted `account.card_network`; fall back to name heuristics. */
export function resolveCardNetwork(fromApi: string | null | undefined, name: string): CardNetwork {
  if (
    fromApi === 'visa' ||
    fromApi === 'mastercard' ||
    fromApi === 'unionpay' ||
    fromApi === 'generic'
  ) {
    return fromApi
  }
  return inferCardNetwork(name)
}
