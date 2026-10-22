/** Equal device-pixel tick widths, with endpoint gaps included in the spacing. */
export function budgetPaceRulerGeometry(
  width: number,
  dpr: number,
  left: number,
  actualRatio: number,
  projectedRatio?: number | null
) {
  const finiteRatio = (value: number | null | undefined) =>
    value != null && Number.isFinite(value) ? Math.max(0, value) : 0
  const maxRatio = Math.max(1, finiteRatio(actualRatio), finiteRatio(projectedRatio))
  const scale = dpr > 0 ? dpr : 1
  const origin = (Math.round(left * scale) - left * scale) / scale
  const tickWidth = Math.max(1, Math.round(2 * scale)) / scale
  const endX = origin + Math.max(0, Math.round(width * scale) / scale - tickWidth)
  const position = (ratio: number) =>
    origin +
    tickWidth / 2 +
    Math.round(Math.min(1, finiteRatio(ratio) / maxRatio) * (endX - origin) * scale) / scale
  const actualLeft = position(Number.isFinite(actualRatio) ? actualRatio : 0) - tickWidth / 2
  const segment = (start: number, end: number, includeStart: boolean) => {
    const span = Math.round((end - start) * scale)
    if (span <= 0) return []
    const intervals = Math.max(1, Math.round(span / Math.max(2, Math.round(7.65 * scale))))
    return Array.from(
      { length: intervals - (includeStart ? 0 : 1) },
      (_, index) =>
        start + Math.round(((index + (includeStart ? 0 : 1)) * span) / intervals) / scale
    )
  }
  const remainingTicks = segment(actualLeft, endX, false)
  const ticks = [...segment(origin, actualLeft, true), ...remainingTicks]
  const positions = [...ticks, endX]
  const markerIndex = (ratio: number | null) => {
    if (ratio == null || !Number.isFinite(ratio)) return null
    const target = position(ratio) - tickWidth / 2
    let nearest = 0
    for (let i = 1; i < positions.length; i++) {
      if (Math.abs(positions[i] - target) < Math.abs(positions[nearest] - target)) nearest = i
    }
    return nearest
  }
  const markerCenter = (ratio: number | null) => {
    const index = markerIndex(ratio)
    return index == null ? undefined : positions[index] + tickWidth / 2
  }
  return { tickWidth, ticks, remainingTicks, endX, maxRatio, position, markerIndex, markerCenter }
}

export type BudgetPaceRulerGeometry = ReturnType<typeof budgetPaceRulerGeometry>
