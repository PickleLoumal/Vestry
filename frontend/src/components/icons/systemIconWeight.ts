import type { IconSvgElement } from '@hugeicons/react'

/** A small, shared reduction for interface artwork; category artwork keeps its authored weight. */
export const SYSTEM_ICON_STROKE_SCALE = 0.85

export function systemIconStrokeWidth(width: number | string): number {
  return Number((Number(width) * SYSTEM_ICON_STROKE_SCALE).toFixed(4))
}

const weightedIcons = new WeakMap<IconSvgElement, Map<number, IconSvgElement>>()

export function systemIconArtwork(icon: IconSvgElement, weightScale = 1): IconSvgElement {
  const variants = weightedIcons.get(icon) ?? new Map<number, IconSvgElement>()
  const cached = variants.get(weightScale)
  if (cached) return cached
  const weighted: IconSvgElement = icon.map(([tag, attributes]) => [
    tag,
    attributes.strokeWidth === undefined
      ? attributes
      : { ...attributes, strokeWidth: systemIconStrokeWidth(Number(attributes.strokeWidth) * weightScale) },
  ])
  variants.set(weightScale, weighted)
  weightedIcons.set(icon, variants)
  return weighted
}
