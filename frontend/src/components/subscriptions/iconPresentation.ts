export type SubscriptionIconPresentation = 'logo' | 'native-app-icon'

type SvgBounds = {
  minX: number
  minY: number
  width: number
  height: number
}

const detectionCache = new Map<string, Promise<SubscriptionIconPresentation>>()

function parseSvgBounds(svg: string): SvgBounds | null {
  const svgTag = svg.match(/<svg\b[^>]*>/i)?.[0]
  if (!svgTag) return null

  const viewBox = svgTag.match(/\bviewBox=(["'])([^"']+)\1/i)?.[2]
  if (viewBox) {
    const values = viewBox
      .trim()
      .split(/[\s,]+/)
      .map((value) => Number(value))
    if (values.length === 4 && values.every(Number.isFinite)) {
      const [minX, minY, width, height] = values
      return width > 0 && height > 0 ? { minX, minY, width, height } : null
    }
  }

  const width = Number(svgTag.match(/\bwidth=(["'])([\d.]+)\1/i)?.[2])
  const height = Number(svgTag.match(/\bheight=(["'])([\d.]+)\1/i)?.[2])
  return Number.isFinite(width) && Number.isFinite(height) && width > 0 && height > 0
    ? { minX: 0, minY: 0, width, height }
    : null
}

function getAttribute(attrs: string, name: string): string | null {
  return attrs.match(new RegExp(`\\b${name}=(["'])(.*?)\\1`, 'i'))?.[2] ?? null
}

function getFill(attrs: string): string | null {
  const directFill = getAttribute(attrs, 'fill')
  if (directFill) return directFill.trim()

  const style = getAttribute(attrs, 'style')
  return style?.match(/(?:^|;)\s*fill\s*:\s*([^;]+)/i)?.[1]?.trim() ?? null
}

function hexToRgb(fill: string): { r: number; g: number; b: number } | null {
  const raw = fill.trim().replace(/^#/, '')
  if (/^[0-9a-f]{3}$/i.test(raw)) {
    const [r, g, b] = raw.split('').map((part) => Number.parseInt(part + part, 16))
    return { r, g, b }
  }
  if (/^[0-9a-f]{6}$/i.test(raw)) {
    return {
      r: Number.parseInt(raw.slice(0, 2), 16),
      g: Number.parseInt(raw.slice(2, 4), 16),
      b: Number.parseInt(raw.slice(4, 6), 16),
    }
  }
  return null
}

function isColoredAppIconFill(fill: string | null): boolean {
  if (!fill) return false
  const normalized = fill.trim().toLowerCase()
  if (normalized === 'none' || normalized === 'transparent') return false
  if (normalized.includes('url(')) return true

  const rgb = hexToRgb(normalized)
  if (!rgb) return false

  const max = Math.max(rgb.r, rgb.g, rgb.b)
  const min = Math.min(rgb.r, rgb.g, rgb.b)
  const luma = 0.2126 * rgb.r + 0.7152 * rgb.g + 0.0722 * rgb.b

  return max - min >= 24 && luma >= 35 && luma <= 235
}

function firstRenderableShape(svg: string): { tag: string; attrs: string } | null {
  const withoutDefs = svg.replace(/<defs\b[\s\S]*?<\/defs>/gi, '')
  const matches = withoutDefs.matchAll(/<(path|rect|circle|ellipse)\b([^>]*)>/gi)
  for (const match of matches) {
    const attrs = match[2] ?? ''
    if (/display\s*:\s*none/i.test(attrs) || /\bdisplay=(["'])none\1/i.test(attrs)) continue
    if (/\bopacity=(["'])0\1/i.test(attrs)) continue
    if (getFill(attrs)?.toLowerCase() === 'none') continue
    return { tag: match[1].toLowerCase(), attrs }
  }
  return null
}

function shapeCoversCanvas(shape: { tag: string; attrs: string }, bounds: SvgBounds): boolean {
  const squareTolerance = Math.max(bounds.width, bounds.height) * 0.05
  if (Math.abs(bounds.width - bounds.height) > squareTolerance) return false

  if (shape.tag === 'rect') {
    const x = Number(getAttribute(shape.attrs, 'x') ?? bounds.minX)
    const y = Number(getAttribute(shape.attrs, 'y') ?? bounds.minY)
    const width = Number(getAttribute(shape.attrs, 'width') ?? bounds.width)
    const height = Number(getAttribute(shape.attrs, 'height') ?? bounds.height)
    return (
      x <= bounds.minX + bounds.width * 0.03 &&
      y <= bounds.minY + bounds.height * 0.03 &&
      x + width >= bounds.minX + bounds.width * 0.97 &&
      y + height >= bounds.minY + bounds.height * 0.97
    )
  }

  if (shape.tag !== 'path') return false

  const d = getAttribute(shape.attrs, 'd')
  if (!d) return false
  const values = Array.from(d.matchAll(/-?\d*\.?\d+(?:e[-+]?\d+)?/gi), (match) =>
    Number(match[0])
  ).filter(Number.isFinite)
  if (values.length < 12) return false

  const min = Math.min(...values)
  const max = Math.max(...values)
  return min <= bounds.minX + bounds.width * 0.03 && max >= bounds.minX + bounds.width * 0.97
}

export function detectNativeAppIconSvg(svg: string): boolean {
  const bounds = parseSvgBounds(svg)
  if (!bounds) return false

  const shape = firstRenderableShape(svg)
  if (!shape) return false

  return isColoredAppIconFill(getFill(shape.attrs)) && shapeCoversCanvas(shape, bounds)
}

export function getSubscriptionIconPresentation(
  iconUrl: string
): Promise<SubscriptionIconPresentation> {
  const cached = detectionCache.get(iconUrl)
  if (cached) return cached

  const task = fetch(iconUrl)
    .then((response) => (response.ok ? response.text() : ''))
    .then((svg) => (detectNativeAppIconSvg(svg) ? 'native-app-icon' : 'logo'))
    .catch(() => 'logo' as const)
  detectionCache.set(iconUrl, task)
  return task
}

export function clearSubscriptionIconPresentationCacheForTest(): void {
  detectionCache.clear()
}
