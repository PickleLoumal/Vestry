/** Fit the visible app tile, rather than a macOS artwork's transparent canvas. */
export function getNativeArtworkTransform(
  pixels: Uint8ClampedArray,
  size: number
): string | undefined {
  let left = size
  let top = size
  let right = -1
  let bottom = -1
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      // Ignore the translucent drop shadow around the solid app tile.
      if (pixels[(y * size + x) * 4 + 3] < 128) continue
      left = Math.min(left, x)
      top = Math.min(top, y)
      right = Math.max(right, x)
      bottom = Math.max(bottom, y)
    }
  }
  if (right < left) return undefined
  const side = Math.max(right - left + 1, bottom - top + 1)
  if (side === size) return undefined
  const x = ((size - left - right - 1) / (2 * size)) * 100
  const y = ((size - top - bottom - 1) / (2 * size)) * 100
  return `scale(${size / side}) translate(${x}%, ${y}%)`
}

// One analysis per artwork URL, shared by list, calendar and preview instances.
const artworkTransforms = new Map<string, string | undefined>()

export function measureNativeArtwork(image: HTMLImageElement): string | undefined {
  if (artworkTransforms.has(image.src)) return artworkTransforms.get(image.src)
  if (!image.naturalWidth || image.naturalWidth !== image.naturalHeight) return undefined
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = image.naturalWidth
  const context = canvas.getContext('2d')
  if (!context) return undefined
  try {
    context.drawImage(image, 0, 0)
    const { data } = context.getImageData(0, 0, canvas.width, canvas.height)
    const transform = getNativeArtworkTransform(data, canvas.width)
    artworkTransforms.set(image.src, transform)
    return transform
  } catch {
    // Unreadable artwork still renders normally; do not replace it with a logo.
    return undefined
  }
}
