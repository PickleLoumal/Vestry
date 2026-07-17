export type CardNetwork = 'visa' | 'mastercard' | 'amex' | 'unionpay' | 'jcb' | 'generic'

/** Fallback when `card_network` is missing (older API) or unknown. */
export function inferCardNetwork(name: string): CardNetwork {
  const normalized = name.toLowerCase()
  if (normalized.includes('visa')) return 'visa'
  if (normalized.includes('mastercard') || normalized.includes('master')) return 'mastercard'
  if (
    normalized.includes('american express') ||
    normalized.includes('amex') ||
    normalized.includes('美國運通') ||
    normalized.includes('美国运通')
  ) {
    return 'amex'
  }
  if (
    normalized.includes('unionpay') ||
    normalized.includes('银联') ||
    normalized.includes('銀聯')
  ) {
    return 'unionpay'
  }
  if (normalized.includes('jcb')) return 'jcb'
  return 'generic'
}

/** Prefer persisted `account.card_network`; fall back to name heuristics. */
export function resolveCardNetwork(fromApi: string | null | undefined, name: string): CardNetwork {
  if (
    fromApi === 'visa' ||
    fromApi === 'mastercard' ||
    fromApi === 'amex' ||
    fromApi === 'unionpay' ||
    fromApi === 'jcb' ||
    fromApi === 'generic'
  ) {
    return fromApi
  }
  return inferCardNetwork(name)
}
