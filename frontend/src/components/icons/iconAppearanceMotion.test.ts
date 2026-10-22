import { describe, expect, it } from 'vitest'
import { updateIconAppearanceDelays } from './iconAppearanceMotion'

describe('icon color wave viewport', () => {
  it('only animates intersecting tiles and avoids repeated DOM writes', () => {
    const root = document.createElement('div')
    root.getBoundingClientRect = () => ({ top: 100, bottom: 180 } as DOMRect)
    const tiles = [60, 100, 140, 180].map(top => {
      const tile = document.createElement('button')
      tile.dataset.iconTile = ''
      tile.getBoundingClientRect = () => ({ top, bottom: top + 40 } as DOMRect)
      root.append(tile)
      return tile
    })
    updateIconAppearanceDelays(root)
    expect(tiles.map(tile => tile.dataset.iconVisible)).toEqual(['false', 'true', 'true', 'false'])
    const observer = new MutationObserver(() => {})
    observer.observe(root, { subtree: true, attributes: true })
    updateIconAppearanceDelays(root)
    expect(observer.takeRecords()).toHaveLength(0)
    observer.disconnect()
  })
})
