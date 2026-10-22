import type { IconAppearance } from './iconAppearance'

const cache = new WeakMap<IconAppearance, Partial<Record<'light' | 'dark', IconAppearance>>>()

const luminance = (rgb: number[]) => rgb.reduce((sum, channel, i) => {
  const linear = channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
  return sum + linear * [0.2126, 0.7152, 0.0722][i]
}, 0)

/** Adjust lightness only when a custom swatch disappears into the theme surface.
 * Keep the authored hue/chroma and leave the stored swatch untouched. */
export function themeIconColor(hex: string, theme: 'light' | 'dark'): string {
  const rgb = [1, 3, 5].map(i => Number.parseInt(hex.slice(i, i + 2), 16) / 255)
  const background = luminance(Array(3).fill(theme === 'dark' ? 48 / 255 : 244 / 255))
  const contrast = (channels: number[]) => {
    const foreground = luminance(channels)
    return (Math.max(foreground, background) + 0.05) / (Math.min(foreground, background) + 0.05)
  }
  if (contrast(rgb) >= 3) return hex
  const max = Math.max(...rgb), min = Math.min(...rgb)
  const lightness = (max + min) / 2
  const chroma = max - min
  // Preserve absolute chroma, not HSL saturation: near-white #fafdff has
  // 100% HSL saturation despite looking neutral. Holding saturation while
  // darkening it would manufacture a vivid blue that the user never chose.
  const hueChannels = rgb.map(channel => chroma === 0 ? 0 : (channel - min) / chroma)
  const at = (l: number) => {
    const c = Math.min(chroma, 1 - Math.abs(2 * l - 1))
    return hueChannels.map(channel => channel * c + l - c / 2)
  }
  let low = 0, high = 1
  for (let i = 0; i < 20; i++) {
    const amount = (low + high) / 2
    const l = lightness + ((theme === 'dark' ? 1 : 0) - lightness) * amount
    if (contrast(at(l)) >= 3.05) high = amount
    else low = amount
  }
  const result = at(lightness + ((theme === 'dark' ? 1 : 0) - lightness) * high)
  return `#${result.map(channel => Math.round(channel * 255).toString(16).padStart(2, '0')).join('')}`
}

export function themedIconAppearance(config: IconAppearance, theme: 'light' | 'dark'): IconAppearance {
  if (!config.customColors) return config
  const cached = cache.get(config) ?? {}
  if (cached[theme]) return cached[theme]!
  const colors = { ...config.colors }
  for (const role of ['primary', 'secondary', 'tertiary'] as const) {
    colors[role] = config.colors[role].map(color => themeIconColor(color, theme)) as [string, string]
  }
  const result = { ...config, colors }
  cached[theme] = result
  cache.set(config, cached)
  return result
}
