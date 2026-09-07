import { afterEach, describe, expect, it, vi } from 'vitest'
import { createLensMap } from './lens-map'

describe('recovered rounded lens map', () => {
  afterEach(() => vi.unstubAllGlobals())
  it('encodes neutral exterior, directional refraction and specular energy', () => {
    let pixels = new Uint8ClampedArray()
    const context = {
      createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      putImageData: (image: { data: Uint8ClampedArray }) => {
        pixels = image.data
      },
    }
    vi.stubGlobal('document', {
      createElement: () => ({ getContext: () => context, toDataURL: () => 'data:image/png;test' }),
    })
    expect(
      createLensMap(100, 120, 20, {
        depth: 0.125,
        specAngle: 45,
        glow: 0.4,
        glowSpread: 1,
        glowExp: 1.5,
        edge: 0.3,
        edgeWidth: 0.1,
        edgeExp: 1.5,
      })
    ).toBe('data:image/png;test')
    expect(Array.from(pixels.slice(0, 4))).toEqual([128, 128, 128, 255])
    const left = (60 * 100 + 1) * 4
    const right = (60 * 100 + 98) * 4
    expect(pixels[left]).toBeGreaterThan(128)
    expect(pixels[right]).toBeLessThan(128)
    expect(pixels[left + 2]).toBeGreaterThan(128)
  })
  it('degrades without a canvas context', () => {
    vi.stubGlobal('document', { createElement: () => ({ getContext: () => null }) })
    expect(
      createLensMap(10, 10, 2, {
        depth: 0.1,
        specAngle: 45,
        glow: 0.4,
        glowSpread: 1,
        glowExp: 1.5,
        edge: 0.3,
        edgeWidth: 0.1,
        edgeExp: 1.5,
      })
    ).toBe('')
  })
})
