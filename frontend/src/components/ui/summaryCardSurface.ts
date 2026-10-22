import type { CSSProperties } from 'react'

export const SUMMARY_CARD_SURFACE_CLASS =
  'bg-[#f1f1f1] [--summary-glow:rgba(255,255,255,0.85)] dark:bg-[#111111] dark:[--summary-glow:rgba(255,255,255,0.05)]'

export const SUMMARY_CARD_SURFACE_STYLE: CSSProperties = {
  backgroundImage:
    'radial-gradient(ellipse 45% 65% at 50% 100%, var(--summary-glow), transparent 100%)',
  backgroundOrigin: 'border-box',
  backgroundClip: 'border-box',
}
