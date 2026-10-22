import './icon-appearance-motion.css'

/** Shared color wave: 20ms per visible row, 5ms per column, capped at 180ms. */
export function updateIconAppearanceDelays(root: HTMLElement) {
  const { top, bottom } = root.getBoundingClientRect()
  // Batch geometry reads before writing styles to avoid layout thrashing.
  const tiles = [...root.querySelectorAll<HTMLElement>('[data-icon-tile]')].map(tile => ({ tile, rect: tile.getBoundingClientRect() }))
  const firstTop = tiles.find(({ rect }) => rect.bottom > top)?.rect.top ?? top
  let previousTop = Number.NaN
  let row = -1
  let column = 0
  for (const { tile, rect } of tiles) {
    if (rect.top !== previousTop) {
      previousTop = rect.top
      if (rect.top >= firstTop) row++
      column = 0
    }
    const visible = rect.bottom > top && rect.top < bottom
    const visibility = String(visible)
    if (tile.dataset.iconVisible !== visibility) tile.dataset.iconVisible = visibility
    const delay = `${Math.min(180, Math.max(0, row) * 20 + column * 5)}ms`
    if (tile.style.getPropertyValue('--icon-transition-delay') !== delay) {
      tile.style.setProperty('--icon-transition-delay', delay)
    }
    column++
  }
}
