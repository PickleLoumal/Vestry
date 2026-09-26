/** Shared physical-card flip timing. */
export const CARD_FLIP_OPEN = { type: 'spring', stiffness: 260, damping: 24 } as const
export const CARD_FLIP_CLOSE = { type: 'spring', stiffness: 260, damping: 30 } as const

/** The full turn and travel into detail need an even, longer motion without overshoot. */
export const CARD_DETAIL_ENTER = {
  type: 'tween',
  duration: 1,
  ease: [0.4, 0, 0.2, 1],
} as const

export type AccountCardOrigin = {
  accountId: string
  left: number
  top: number
  width: number
  height: number
}

export function readAccountCardOrigin(value: unknown, accountId: string): AccountCardOrigin | null {
  if (!value || typeof value !== 'object') return null
  const origin = value as AccountCardOrigin
  if (origin.accountId !== accountId) return null
  if (![origin.left, origin.top, origin.width, origin.height].every(Number.isFinite)) return null
  return origin.width > 0 && origin.height > 0 ? origin : null
}
