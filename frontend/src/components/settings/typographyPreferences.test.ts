import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import { act, renderHook } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { initializeTypography, parseTypography, setTypography, TYPOGRAPHY_STORAGE_KEY, useTypography } from './typographyPreferences'

let cleanup: (() => void) | undefined
afterEach(() => {
  cleanup?.()
  vi.restoreAllMocks()
  localStorage.clear()
  setTypography({ font: 'inter', weight: '0' })
  localStorage.clear()
})

it('applies a choice globally, restores it after startup and syncs other windows', () => {
  cleanup = initializeTypography()
  const hook = renderHook(useTypography)
  act(() => setTypography({ font: 'rounded', weight: '15' }))
  expect(hook.result.current).toEqual({ font: 'rounded', weight: '15' })
  expect(document.documentElement.dataset.font).toBe('rounded')
  expect(document.documentElement.style.getPropertyValue('--vestry-font-weight-offset')).toBe('15')
  cleanup()
  cleanup = initializeTypography()
  expect(hook.result.current.font).toBe('rounded')
  act(() => window.dispatchEvent(new StorageEvent('storage', {
    key: TYPOGRAPHY_STORAGE_KEY, newValue: JSON.stringify({ font: 'inter', weight: '30' }),
  })))
  expect(hook.result.current).toEqual({ font: 'inter', weight: '30' })
  act(() => window.dispatchEvent(new StorageEvent('storage', { key: null })))
  expect(hook.result.current).toEqual({ font: 'inter', weight: '0' })
})

it('validates persisted values and works when storage is denied', () => {
  for (const value of ['null', '{', '{"font":"unknown","weight":"999"}']) {
    expect(parseTypography(value)).toEqual({ font: 'inter', weight: '0' })
  }
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied') })
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied') })
  cleanup = initializeTypography()
  expect(() => setTypography({ font: 'rounded' })).not.toThrow()
  expect(document.documentElement.dataset.font).toBe('rounded')
})

it('uses the same validated preferences before first paint and after React startup', () => {
  const source = readFileSync('public/theme-init.js', 'utf8')
  for (const raw of [null, 'null', '{', '{"font":"rounded","weight":"50"}', '{"font":"bad","weight":"999"}']) {
    const style = { colorScheme: '', setProperty: vi.fn() }
    const element = { dataset: { font: '' }, style, classList: { toggle: vi.fn() } }
    runInNewContext(source, {
      localStorage: { getItem: (key: string) => key === TYPOGRAPHY_STORAGE_KEY ? raw : null },
      matchMedia: () => ({ matches: false }), document: { documentElement: element },
    })
    const expected = parseTypography(raw)
    if (raw !== '{') {
      expect(element.dataset.font).toBe(expected.font)
      expect(style.setProperty).toHaveBeenCalledWith('--vestry-font-weight-offset', expected.weight)
    }
  }
})

it('reduces previously saved heavier choices without resetting the selected font', () => {
  expect(parseTypography('{"font":"rounded","weight":"50"}')).toEqual({ font: 'rounded', weight: '15' })
  expect(parseTypography('{"font":"inter","weight":"100"}')).toEqual({ font: 'inter', weight: '30' })
})
