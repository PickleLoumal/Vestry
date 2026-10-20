import { act, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { VestryIcon } from './VestryIcon'
import {
  DEFAULT_ICON_APPEARANCE as defaults,
  ICON_APPEARANCE_STORAGE_KEY,
  parseIconAppearanceDocument,
  saveIconAppearance,
} from './iconAppearance'
vi.mock('next-themes', () => ({ useTheme: () => ({ resolvedTheme: 'light' }) }))
beforeEach(() => {
  localStorage.clear()
  saveIconAppearance({ defaults: null, overrides: {} })
})
it('validates stored settings and drops unknown icons and invalid colors', () => {
  expect(
    parseIconAppearanceDocument({
      defaults: { ...defaults, angle: Number.NaN },
      overrides: { invalid: defaults, housing: { ...defaults, colors: {} } },
    })
  ).toEqual({ defaults: null, overrides: {} })
})
it('applies saved colors live, preserves masks and keeps picker previews independent', () => {
  const { container } = render(
    <>
      <VestryIcon usage="category" name="pencil" label="App icon" />
      <VestryIcon usage="category" name="pencil" label="Picker icon" respectPreference={false} />
    </>
  )
  const before = screen.getByRole('img', { name: 'Picker icon' }).innerHTML
  act(() =>
    saveIconAppearance({
      defaults: {
        ...defaults,
        customColors: true,
        colors: { ...defaults.colors, primary: ['#FF0000', '#0000FF'] },
      },
      overrides: {},
    })
  )
  const app = screen.getByRole('img', { name: 'App icon' })
  expect(app.querySelector('stop[stop-color="#FF0000"]')).not.toBeNull()
  expect(app.querySelector('mask rect')).toHaveAttribute('fill', 'white')
  expect(screen.getByRole('img', { name: 'Picker icon' }).innerHTML).toBe(before)
  expect(container.querySelector('image,img')).toBeNull()
  expect(JSON.parse(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)!).defaults.customColors).toBe(
    true
  )
})
it('supports per-icon overrides and solid paint in every mode', () => {
  for (const mode of [
    'automatic',
    'monochrome',
    'hierarchical',
    'palette',
    'multicolor',
  ] as const) {
    const { container, unmount } = render(
      <VestryIcon usage="category"
        name="housing"
        respectPreference={false}
        previewAppearance={{ ...defaults, mode, customColors: true, paint: 'solid' }}
      />
    )
    expect(container.querySelector('svg')).toHaveAttribute('data-vestry-mode', mode)
    for (const gradient of container.querySelectorAll('linearGradient')) {
      const stops = [...gradient.querySelectorAll('stop')]
      expect(stops[0].getAttribute('stop-color')).toBe(stops.at(-1)!.getAttribute('stop-color'))
    }
    unmount()
  }
  act(() =>
    saveIconAppearance({ defaults, overrides: { housing: { ...defaults, mode: 'palette' } } })
  )
  const { container } = render(<VestryIcon usage="category" name="housing" />)
  expect(container.querySelector('svg')).toHaveAttribute('data-vestry-mode', 'palette')
})
it('does not apply an unsuccessful save', () => {
  const { container } = render(<VestryIcon usage="category" name="housing" />)
  const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw Error('full')
  })
  expect(() =>
    saveIconAppearance({ defaults: { ...defaults, mode: 'palette' }, overrides: {} })
  ).toThrow('full')
  expect(container.querySelector('svg')).toHaveAttribute('data-vestry-mode', 'multicolor')
  spy.mockRestore()
})
it('rotates user-space gradients without losing their authored center or length', () => {
  const {container} = render(<VestryIcon usage="category" name="archive_box" respectPreference={false} previewAppearance={{...defaults,angle:0}} />)
  const gradient=container.querySelector('linearGradient[gradientUnits="userSpaceOnUse"]')
  expect(gradient).not.toBeNull()
  expect(Number(gradient?.getAttribute('y1'))).toBeCloseTo(Number(gradient?.getAttribute('y2')))
  expect(Number(gradient?.getAttribute('x2'))).toBeGreaterThan(Number(gradient?.getAttribute('x1')))
})
it('adapts low-contrast custom colors without mutating saved swatches', () => {
  const config = {...defaults, mode:'monochrome' as const, paint:'solid' as const, customColors:true,
    colors:{...defaults.colors,primary:['#0f172a','#0f172a'] as [string,string]}}
  const {container,rerender}=render(<VestryIcon usage="category" name="housing" appearance="light" previewAppearance={config} />)
  expect(container.querySelector('stop')).toHaveAttribute('stop-color','#0f172a')
  rerender(<VestryIcon usage="category" name="housing" appearance="dark" previewAppearance={config} />)
  expect(container.querySelector('stop')).not.toHaveAttribute('stop-color','#0f172a')
  expect(config.colors.primary).toEqual(['#0f172a','#0f172a'])
  const lightConfig={...config,colors:{...config.colors,primary:['#ffffff','#eeeeee'] as [string,string]}}
  rerender(<VestryIcon usage="category" name="housing" appearance="light" previewAppearance={lightConfig} />)
  expect(container.querySelector('stop')).not.toHaveAttribute('stop-color','#ffffff')
})

it('refreshes cached appearance when another window changes or clears storage', () => {
  const {container} = render(<VestryIcon usage="category" name="housing" />)
  act(() => {
    localStorage.setItem(ICON_APPEARANCE_STORAGE_KEY, JSON.stringify({defaults:{...defaults,mode:'monochrome'},overrides:{}}))
    window.dispatchEvent(new StorageEvent('storage', {key:ICON_APPEARANCE_STORAGE_KEY}))
  })
  expect(container.querySelector('svg')).toHaveAttribute('data-vestry-mode','monochrome')
  act(() => {
    localStorage.clear()
    window.dispatchEvent(new StorageEvent('storage', {key:null}))
  })
  expect(container.querySelector('svg')).toHaveAttribute('data-vestry-mode','multicolor')
})

it('keeps interface glyphs mono while category glyphs follow saved rendering, across updates', () => {
  const { container } = render(<><VestryIcon name="housing" label="Interface" /><VestryIcon usage="category" name="housing" label="Category" /></>)
  const ui = container.querySelector('[aria-label="Interface"]')!
  const category = container.querySelector('[aria-label="Category"]')!
  for (const mode of ['palette', 'hierarchical', 'multicolor'] as const) {
    act(() => saveIconAppearance({defaults:{...defaults,mode},overrides:{}}))
    expect(ui).toHaveAttribute('data-vestry-mode','monochrome')
    expect(ui.querySelector('path[stroke="currentColor"]')).not.toBeNull()
    expect(ui.querySelector('path[stroke^="url("]')).toBeNull()
    expect(category).toHaveAttribute('data-vestry-mode',mode)
  }
})
