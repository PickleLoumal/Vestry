import { expect, it } from 'vitest'
import { DEFAULT_ICON_APPEARANCE } from './iconAppearance'
import { themedIconAppearance, themeIconColor } from './iconThemeColors'

it('adapts opposite extremes while preserving readable custom colors', () => {
  expect(themeIconColor('#ffffff', 'dark')).toBe('#ffffff')
  expect(themeIconColor('#000000', 'light')).toBe('#000000')
  expect(themeIconColor('#ffffff', 'light')).not.toBe('#ffffff')
  expect(themeIconColor('#000000', 'dark')).not.toBe('#000000')
  expect(themeIconColor('#808080', 'light')).toBe('#808080')
  expect(themeIconColor('#808080', 'dark')).toBe('#808080')
})

it('adapts all gradient roles once per theme, preserving saved and default palettes', () => {
  const config = { ...DEFAULT_ICON_APPEARANCE, customColors: true }
  const original = JSON.stringify(config)
  const light = themedIconAppearance(config, 'light')
  expect(themedIconAppearance(config, 'light')).toBe(light)
  expect(themedIconAppearance(config, 'dark')).not.toBe(light)
  expect(JSON.stringify(config)).toBe(original)
  expect(themedIconAppearance(DEFAULT_ICON_APPEARANCE, 'dark')).toBe(DEFAULT_ICON_APPEARANCE)
})


it.each(['#fafdff', '#fcfdff', '#010203', '#000001'])('does not amplify near-neutral chroma for %s', (color) => {
  for (const theme of ['light', 'dark'] as const) {
    const adjusted = themeIconColor(color, theme)
    const channels = [1, 3, 5].map(i => parseInt(adjusted.slice(i, i + 2), 16))
    const original = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16))
    expect(Math.max(...channels) - Math.min(...channels)).toBeLessThanOrEqual(Math.max(...original) - Math.min(...original) + 1)
  }
})

it('always derives theme colors from the saved swatch across repeated theme switches', () => {
  const config = { ...DEFAULT_ICON_APPEARANCE, customColors: true,
    colors: { ...DEFAULT_ICON_APPEARANCE.colors, primary: ['#fcfdff', '#fcfdff'] as [string, string] } }
  const light = themedIconAppearance(config, 'light')
  themedIconAppearance(config, 'dark')
  expect(themedIconAppearance(config, 'light')).toBe(light)
  const black = { ...config, colors: { ...config.colors, primary: ['#000000', '#000000'] as [string, string] } }
  expect(themedIconAppearance(black, 'light').colors.primary[0]).toBe('#000000')
  const dark = themedIconAppearance(black, 'dark').colors.primary[0]
  expect(dark.slice(1, 3)).toBe(dark.slice(3, 5))
  expect(dark.slice(3, 5)).toBe(dark.slice(5, 7))
  expect(config.colors.primary[0]).toBe('#fcfdff')
})
