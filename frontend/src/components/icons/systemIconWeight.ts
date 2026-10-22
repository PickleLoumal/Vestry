import type { IconSvgElement } from '@hugeicons/react'

/** A small, shared reduction for interface artwork; category artwork keeps its authored weight. */
export const SYSTEM_ICON_STROKE_SCALE = 0.85

export function systemIconStrokeWidth(width: number | string): number {
  return Number((Number(width) * SYSTEM_ICON_STROKE_SCALE).toFixed(4))
}

const weightedIcons = new WeakMap<IconSvgElement, IconSvgElement>()

export function systemIconArtwork(icon: IconSvgElement): IconSvgElement {
  const cached = weightedIcons.get(icon)
  if (cached) return cached
  const weighted: IconSvgElement = icon.map(([tag, attributes]) => [
    tag,
    attributes.strokeWidth === undefined
      ? attributes
      : { ...attributes, strokeWidth: systemIconStrokeWidth(attributes.strokeWidth) },
  ])
  weightedIcons.set(icon, weighted)
  return weighted
}
