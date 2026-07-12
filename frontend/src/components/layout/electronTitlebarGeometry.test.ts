import { describe, expect, it } from 'vitest'
import { resolveElectronTitlebarGeometry } from './electronTitlebarGeometry'

describe('resolveElectronTitlebarGeometry', () => {
  it('clears the native traffic lights in a windowed hiddenInset titlebar', () => {
    expect(
      resolveElectronTitlebarGeometry({
        rect: { x: 78, y: 0, width: 1362, height: 40 },
        overlayVisible: true,
      })
    ).toEqual({
      controlsVisible: true,
      toggleLeftPx: 84,
      toolbarClearPx: 118,
    })
  })

  it('removes the invisible traffic-light gap in macOS fullscreen', () => {
    expect(
      resolveElectronTitlebarGeometry({
        rect: { x: 0, y: 0, width: 0, height: 0 },
        overlayVisible: false,
      })
    ).toEqual({
      controlsVisible: false,
      toggleLeftPx: 8,
      toolbarClearPx: 42,
    })
  })

  it('treats a zero-sized rect as fullscreen when visible is unavailable', () => {
    expect(
      resolveElectronTitlebarGeometry({
        rect: { x: 0, y: 0, width: 0, height: 0 },
      }).controlsVisible
    ).toBe(false)
  })
})
