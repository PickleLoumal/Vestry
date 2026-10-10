import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import postcss from 'postcss'
import { expect, it } from 'vitest'

const palette = postcss.parse(readFileSync('src/theme.css', 'utf8'))
function tokens(selector: string) {
  const values = new Map<string, string>()
  palette.walkRules(selector, (rule) => {
    rule.walkDecls((decl) => {
      values.set(decl.prop, decl.value)
    })
  })
  return values
}
const light = tokens(':root')
const dark = tokens(':root.dark')
function color(mode: Map<string, string>, name: string) {
  const value = mode.get(name)
  if (!value) throw new Error(`Missing theme token: ${name}`)
  return value
}
function luminance(hex: string) {
  const parts = hex.slice(1).match(/../g)
  if (!parts || parts.length !== 3) throw new Error(`Expected hex color: ${hex}`)
  const channels = parts.map((value) => Number.parseInt(value, 16) / 255)
  return channels
    .map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4))
    .reduce((total, value, index) => total + value * [0.2126, 0.7152, 0.0722][index], 0)
}
function contrast(a: string, b: string) {
  const x = luminance(a)
  const y = luminance(b)
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

it('provides complete palettes and readable text/surface pairs in both modes', () => {
  expect([...dark.keys()].sort()).toEqual([...light.keys()].sort())
  for (const mode of [light, dark]) {
    for (const surface of ['background', 'card', 'popover', 'muted', 'shell']) {
      for (const ink of ['foreground', 'strong', 'secondary-text', 'muted-foreground']) {
        expect(
          contrast(color(mode, `--${surface}`), color(mode, `--${ink}`)),
          `${surface}/${ink}`
        ).toBeGreaterThanOrEqual(4.5)
      }
    }
    for (const pair of ['primary', 'inverse']) {
      expect(
        contrast(color(mode, `--${pair}`), color(mode, `--${pair}-foreground`))
      ).toBeGreaterThanOrEqual(4.5)
    }
    for (const hue of ['amber', 'red', 'emerald', 'blue']) {
      expect(
        contrast(color(mode, `--${hue}-soft`), color(mode, `--${hue}-ink`))
      ).toBeGreaterThanOrEqual(4.5)
    }
  }
  // Decorative separators should not compete with text in the dark theme.
  expect(contrast(color(dark, '--border'), color(dark, '--background'))).toBeLessThan(1.6)
})

it('sets the initial color scheme before React, including storage-denied environments', () => {
  const source = readFileSync('public/theme-init.js', 'utf8')
  for (const [preference, osDark, expected] of [
    ['light', true, 'light'],
    ['dark', false, 'dark'],
    ['system', true, 'dark'],
    [null, false, 'light'],
  ] as const) {
    document.documentElement.className = ''
    runInNewContext(source, {
      document,
      localStorage: { getItem: () => preference },
      matchMedia: () => ({ matches: osDark }),
    })
    expect(document.documentElement).toHaveClass(expected)
    expect(document.documentElement.style.colorScheme).toBe(expected)
  }
  runInNewContext(source, {
    document,
    localStorage: {
      getItem: () => {
        throw new Error('blocked')
      },
    },
    matchMedia: () => ({ matches: true }),
  })
  expect(document.documentElement).toHaveClass('dark')
  document.documentElement.className = ''
  document.documentElement.style.colorScheme = ''
})
