import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import { IconSettingsPage } from './IconSettingsPage'
import { ICON_APPEARANCE_STORAGE_KEY } from '@/components/icons/iconAppearance'
const themeState = vi.hoisted(() => ({ resolvedTheme: 'light' as string | undefined }))
vi.mock('next-themes', () => ({ useTheme: () => themeState }))
vi.mock('@/components/layout/NavigationState', () => ({
  useNavigationScroll: () => ({ current: null }),
}))
beforeEach(() => {
  themeState.resolvedTheme = 'light'
  localStorage.clear()
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
    }))
  )
})
it('previews unsaved mode changes, discards and saves across remounts', async () => {
  const user = userEvent.setup()
  const { container, unmount } = render(<IconSettingsPage />)
  await user.click(screen.getByRole('combobox', { name: 'Rendering mode' }))
  await user.click(screen.getByRole('button', { name: 'Monochrome', exact: true }))
  expect(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)).toBeNull()
  expect(container.querySelector('[data-icon-tile] svg')).toHaveAttribute(
    'data-vestry-mode',
    'monochrome'
  )
  await user.click(screen.getByRole('button', { name: 'Discard' }))
  expect(container.querySelector('[data-icon-tile] svg')).toHaveAttribute(
    'data-vestry-mode',
    'multicolor'
  )
  await user.click(screen.getByRole('combobox', { name: 'Rendering mode' }))
  await user.click(screen.getByRole('button', { name: 'Palette', exact: true }))
  await user.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(JSON.parse(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)!).defaults.mode).toBe(
    'palette'
  )
  unmount()
  render(<IconSettingsPage />)
  expect(screen.getByRole('combobox', { name: 'Rendering mode' })).toHaveTextContent('Palette')
})
it('filters the catalog and saves a selected-icon override without changing library defaults', async () => {
  const user = userEvent.setup()
  render(<IconSettingsPage />)
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search icons' }), {
    target: { value: 'housing' },
  })
  expect(
    screen.getAllByRole('button').filter((el) => el.hasAttribute('data-icon-tile'))
  ).toHaveLength(1)
  await user.click(screen.getByRole('combobox', { name: 'Apply changes to' }))
  await user.click(screen.getByRole('button', { name: 'Selected category icon', exact: true }))
  await user.click(screen.getByRole('combobox', { name: 'Rendering mode' }))
  await user.click(screen.getByRole('button', { name: 'Monochrome', exact: true }))
  await user.click(screen.getByRole('button', { name: 'Save changes' }))
  const saved = JSON.parse(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)!)
  expect(saved.defaults).toBeNull()
  expect(saved.overrides.housing.mode).toBe('monochrome')
})
it('recolors the whole inline SVG preview through the existing color picker', () => {
  const { container } = render(<IconSettingsPage />)
  fireEvent.click(screen.getByRole('switch', { name: 'Custom colors' }))
  fireEvent.click(screen.getAllByRole('button', { name: 'Change color' })[0])
  const swatch = screen.getAllByRole('button', { name: /^Set color / })[0]
  const color = swatch.getAttribute('aria-label')!.replace('Set color ', '')
  fireEvent.click(swatch)
  const tiles = container.querySelectorAll('[data-icon-tile]')
  expect(tiles.length).toBeGreaterThan(200)
  expect(tiles[0].querySelector(`stop[stop-color="${color}"]`)).not.toBeNull()
  expect(tiles[1].querySelector(`stop[stop-color="${color}"]`)).not.toBeNull()
  expect(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)).toBeNull()
})
it('uses shared appearance selection and slider with keyboard control', () => {
  const { container } = render(<IconSettingsPage />)
  expect(container.querySelector('select,input[type="checkbox"],input[type="range"]')).toBeNull()
  expect(screen.getByRole('combobox', { name: 'Preview appearance' })).toBeInTheDocument()
  const slider = screen.getByRole('slider', { name: 'Gradient angle' })
  expect(slider).toHaveAttribute('aria-valuemax', '4')
  fireEvent.keyDown(slider, { key: 'ArrowRight' })
  expect(slider).toHaveAttribute('aria-valuenow', '3')
  expect(slider).toHaveAttribute('aria-valuetext', '270°')
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(JSON.parse(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)!).defaults.angle).toBe(270)
  fireEvent.keyDown(slider, { key: 'Home' })
  expect(slider).toHaveAttribute('aria-valuenow', '1')
  expect(slider).toHaveAttribute('aria-valuetext', '0°')
  fireEvent.keyDown(slider, { key: 'End' })
  expect(slider).toHaveAttribute('aria-valuenow', '4')
  expect(slider).toHaveAttribute('aria-valuetext', '360°')
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(JSON.parse(localStorage.getItem(ICON_APPEARANCE_STORAGE_KEY)!).defaults.angle).toBe(360)
})
it('fades both scroll edges only when content remains and resets filtered scrolling', () => {
  const { container } = render(<IconSettingsPage />)
  const viewport = container.querySelector('.icon-editor-grid') as HTMLDivElement
  Object.defineProperties(viewport, {
    scrollHeight: { configurable: true, value: 900 },
    clientHeight: { configurable: true, value: 600 },
    scrollTop: { configurable: true, writable: true, value: 0 },
  })
  fireEvent.scroll(viewport)
  expect(viewport).toHaveAttribute('data-bottom-fade', 'true')
  expect(viewport).toHaveAttribute('data-top-fade', 'false')
  viewport.scrollTop = 100
  fireEvent.scroll(viewport)
  expect(viewport).toHaveAttribute('data-top-fade', 'true')
  expect(viewport).toHaveAttribute('data-bottom-fade', 'true')
  viewport.scrollTop = 300
  fireEvent.scroll(viewport)
  expect(viewport).toHaveAttribute('data-bottom-fade', 'false')
  Object.defineProperty(viewport, 'scrollHeight', { configurable: true, value: 108 })
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search icons' }), {
    target: { value: 'housing' },
  })
  expect(viewport.scrollTop).toBe(0)
  expect(viewport).toHaveAttribute('data-top-fade', 'false')
  expect(viewport).toHaveAttribute('data-bottom-fade', 'false')
})

it('follows the resolved app theme until a preview appearance is chosen', async () => {
  themeState.resolvedTheme = 'dark'
  const { container, rerender } = render(<IconSettingsPage />)
  expect(container.querySelector('[data-preview-theme]')).toHaveAttribute('data-preview-theme', 'dark')
  themeState.resolvedTheme = 'light'
  rerender(<IconSettingsPage />)
  expect(container.querySelector('[data-preview-theme]')).toHaveAttribute('data-preview-theme', 'light')
  const user = userEvent.setup()
  await user.click(screen.getByRole('combobox', { name: 'Preview appearance' }))
  await user.click(screen.getByRole('button', { name: 'Dark', exact: true }))
  rerender(<IconSettingsPage />)
  expect(container.querySelector('[data-preview-theme]')).toHaveAttribute('data-preview-theme', 'dark')
})
