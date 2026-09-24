import { describe, expect, it } from 'vitest'
import { getNativeArtworkTransform } from './nativeArtwork'

function square(size: number, left: number, top: number, side: number, backgroundAlpha = 0) {
  const pixels = new Uint8ClampedArray(size * size * 4)
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      pixels[(y * size + x) * 4 + 3] =
        x >= left && x < left + side && y >= top && y < top + side ? 255 : backgroundAlpha
    }
  }
  return pixels
}

describe('native app artwork geometry', () => {
  it('leaves full-bleed artwork unchanged, as with Spotify and Apple Music', () => {
    expect(getNativeArtworkTransform(square(512, 0, 0, 512), 512)).toBeUndefined()
  })

  it('fits Day One’s measured 412px tile inside its 512px canvas, excluding the shadow', () => {
    expect(getNativeArtworkTransform(square(512, 50, 50, 412, 32), 512)).toBe(
      `scale(${512 / 412}) translate(0%, 0%)`
    )
  })

  it('centers an offset tile as well as scaling it', () => {
    expect(getNativeArtworkTransform(square(100, 10, 20, 60), 100)).toBe(
      'scale(1.6666666666666667) translate(10%, 0%)'
    )
  })

  it('does not zoom artwork whose only transparency is its rounded corners', () => {
    const pixels = square(8, 0, 0, 8)
    for (const index of [0, 7, 56, 63]) pixels[index * 4 + 3] = 0
    expect(getNativeArtworkTransform(pixels, 8)).toBeUndefined()
  })

  it('does not produce invalid geometry for an empty image', () => {
    expect(getNativeArtworkTransform(new Uint8ClampedArray(64), 4)).toBeUndefined()
  })
})
