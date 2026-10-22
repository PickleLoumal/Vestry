import { DEFAULT_ICON_APPEARANCE, saveIconAppearance } from '@/components/icons/iconAppearance'
import { act, fireEvent, render as renderComponent, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, useLocation } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { CategoryCreateDialog } from './CategoryCreateDialog'
import { CategoryIconPicker } from './CategoryIconPicker'
import { resolveCategoryIcon } from '@/components/transactions/categoryResolve'
import { VESTRY_ICON_CATALOG } from '@/components/icons/vestryIconCatalog'

const render = (ui: ReactNode) => renderComponent(ui, { wrapper: MemoryRouter })

function CurrentLocation() {
  return <output aria-label="Current location">{useLocation().pathname}</output>
}

describe('category icons', () => {
  it('searches the complete library and selects a variant without a reset button', () => {
    const onChange = vi.fn()
    render(<CategoryIconPicker name="Coffee" value="vestry:food" onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'Change icon for Coffee' }))
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search icons' }), {
      target: { value: 'coffee' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Mist blue/ }))
    expect(onChange).toHaveBeenCalledWith('vestry:coffee-starbucks-aligned-c02--mist_blue')
    fireEvent.click(screen.getByRole('button', { name: 'Change icon for Coffee' }))
    expect(screen.queryByRole('button', { name: 'Use default icon' })).not.toBeInTheDocument()
    expect(VESTRY_ICON_CATALOG.every((icon) => `vestry:${icon.id}`.length <= 64)).toBe(true)
  })

  it('includes the selected icon in a new category request', async () => {
    const onCreate = vi.fn().mockResolvedValue(undefined)
    render(
      <CategoryCreateDialog
        draft={{ mode: 'category', defaultType: 'expense' }}
        roots={[]}
        onCreate={onCreate}
        onClose={vi.fn()}
      />
    )
    fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), { target: { value: 'Golf' } })
    fireEvent.click(screen.getByRole('button', { name: 'Change icon for Golf' }))
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search icons' }), {
      target: { value: 'golf' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Golf', exact: true }))
    fireEvent.click(screen.getByRole('button', { name: 'Create', exact: true }))
    expect(onCreate).toHaveBeenCalledWith({
      name: 'Golf',
      category_type: 'expense',
      parent_id: null,
      icon_key: 'vestry:sport_golf',
    })
  })

  it('renders persisted Vestry keys in downstream category consumers', () => {
    const Icon = resolveCategoryIcon({ iconKey: 'vestry:food_apple', label: 'Food' })
    const { container } = render(<Icon size={20} />)
    expect(container.querySelector('svg[data-vestry-icon="food_apple"] path')).not.toBeNull()
    expect(container.querySelector('image')).toBeNull()
  })
})

it('resolves saved legacy category keys without the previous icon library', () => {
  const Icon = resolveCategoryIcon({ iconKey: 'ShoppingBag', label: 'Custom category' })
  const { container } = render(<Icon />)
  expect(container.querySelector('svg[data-vestry-icon="shopping"] path')).not.toBeNull()
})

it('fades only when more icons remain below the scroll viewport', () => {
  render(<CategoryIconPicker name="Fade check" onChange={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Change icon for Fade check' }))
  expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
  const viewport = document.querySelector('[data-icon-picker-scroll]') as HTMLDivElement
  Object.defineProperties(viewport, {
    scrollHeight: { configurable: true, value: 600 },
    clientHeight: { configurable: true, value: 320 },
    scrollTop: { configurable: true, writable: true, value: 0 },
  })
  fireEvent.scroll(viewport)
  expect(viewport).toHaveAttribute('data-bottom-fade', 'true')
  expect(viewport).toHaveAttribute('data-top-fade', 'false')
  viewport.scrollTop = 100
  fireEvent.scroll(viewport)
  expect(viewport).toHaveAttribute('data-top-fade', 'true')
  expect(viewport).toHaveAttribute('data-bottom-fade', 'true')
  viewport.scrollTop = 280
  fireEvent.scroll(viewport)
  expect(viewport).toHaveAttribute('data-bottom-fade', 'false')
  Object.defineProperty(viewport, 'scrollHeight', { configurable: true, value: 100 })
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search icons' }), { target: { value: 'golf' } })
  expect(viewport.scrollTop).toBe(0)
  expect(viewport).toHaveAttribute('data-top-fade', 'false')
  expect(viewport).toHaveAttribute('data-bottom-fade', 'false')
})

it('uses the shared search field and saves colors through the existing color picker', () => {
  saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' }, overrides: {} })
  const onColorChange = vi.fn()
  render(<CategoryIconPicker name="Color check" color="#123456" onChange={vi.fn()} onColorChange={onColorChange} />)
  fireEvent.click(screen.getByRole('button', { name: 'Change icon for Color check' }))
  const search = screen.getByRole('searchbox', { name: 'Search icons' })
  fireEvent.change(search, { target: { value: 'golf' } })
  fireEvent.click(screen.getByRole('button', { name: 'Clear search' }))
  expect(search).toHaveValue('')
  fireEvent.click(screen.getByRole('button', { name: 'Change color' }))
  expect(screen.getByRole('button', { name: 'Custom color' })).toBeInTheDocument()
  const swatch = screen.getAllByRole('button', { name: /^Set color / })[0]
  const color = swatch.getAttribute('aria-label')!.replace('Set color ', '')
  fireEvent.click(swatch)
  expect(onColorChange).toHaveBeenCalledWith(color)
  expect(screen.getByRole('searchbox', { name: 'Search icons' })).toBeInTheDocument()
})

it('keeps recent and library previews in sync with saved rendering preferences', () => {
  localStorage.setItem('vestry_recent_category_icons', JSON.stringify(['housing']))
  saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' }, overrides: {} })
  const view = render(<CategoryIconPicker name="Rendering" onChange={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Change icon for Rendering' }))
  const recent = screen.getByRole('button', { name: 'Recent: Housing & utilities' })
  const library = screen.getByRole('button', { name: 'Housing & utilities', exact: true })
  for (const button of [recent, library]) expect(button.querySelector('svg')).toHaveAttribute('data-vestry-mode', 'monochrome')
  act(() => saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'hierarchical' }, overrides: { housing: { ...DEFAULT_ICON_APPEARANCE, mode: 'palette' } } }))
  for (const button of [recent, library]) expect(button.querySelector('svg')).toHaveAttribute('data-vestry-mode', 'palette')
  expect(screen.getByRole('button', { name: 'Rent', exact: true }).querySelector('svg')).toHaveAttribute('data-vestry-mode', 'hierarchical')
  view.unmount()
  saveIconAppearance({ defaults: null, overrides: {} })
  localStorage.removeItem('vestry_recent_category_icons')
})

it.each(['automatic', 'monochrome', 'hierarchical', 'palette', 'multicolor'] as const)('gates category tint for %s', (mode) => {
  saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode }, overrides: {} })
  const onColorChange = vi.fn()
  const view = render(<><CategoryIconPicker name="Tint" value="vestry:social" color="#123456" onChange={vi.fn()} onColorChange={onColorChange} /><CurrentLocation /></>)
  fireEvent.click(screen.getByRole('button', { name: 'Change icon for Tint' }))
  const icon = screen.getByRole('button', { name: 'Social', exact: true }).querySelector('svg')!
  if (mode === 'palette' || mode === 'multicolor') {
    expect(screen.queryByRole('button', { name: 'Change color' })).not.toBeInTheDocument()
    expect(icon.style.color).toBe('')
    const settingsButton = screen.getByRole('button', { name: 'Customize icons in settings' })
    expect(settingsButton.querySelector('svg')).toHaveAttribute('data-vestry-icon', 'settings')
    fireEvent.click(settingsButton)
    expect(screen.getByLabelText('Current location')).toHaveTextContent('/settings/icons')
    expect(screen.queryByRole('searchbox', { name: 'Search icons' })).not.toBeInTheDocument()
    expect(onColorChange).not.toHaveBeenCalled()
  } else {
    expect(screen.getByRole('button', { name: 'Change color' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Customize icons in settings' })).not.toBeInTheDocument()
    expect(icon.style.color).toBe('var(--category-icon-color)')
    expect(document.querySelector<HTMLElement>('[data-icon-picker-scroll]')!.style.getPropertyValue('--category-icon-color')).toBe('#123456')
    expect(icon.querySelector('path[stroke="currentColor"]')).not.toBeNull()
    if (mode !== 'monochrome') expect(icon.querySelector('[opacity="0.68"]')).not.toBeNull()
  }
  view.unmount()
  saveIconAppearance({ defaults: null, overrides: {} })
})

it('updates the shared tint without mutating any library SVG nodes', async () => {
  saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'hierarchical' }, overrides: {} })
  const onChange = vi.fn()
  const view = render(<CategoryIconPicker name="Color performance" color="#123456" onChange={onChange} />)
  fireEvent.click(screen.getByRole('button', { name: 'Change icon for Color performance' }))
  const viewport = document.querySelector<HTMLElement>('[data-icon-picker-scroll]')!
  const icons = [...viewport.querySelectorAll('svg')]
  const changes: MutationRecord[] = []
  const observer = new MutationObserver(records => changes.push(...records))
  for (const icon of icons) observer.observe(icon, { subtree: true, attributes: true, childList: true })
  view.rerender(<CategoryIconPicker name="Color performance" color="#abcdef" onChange={onChange} />)
  await act(async () => { await Promise.resolve() })
  expect(viewport.style.getPropertyValue('--category-icon-color')).toBe('#abcdef')
  expect([...viewport.querySelectorAll('svg')]).toEqual(icons)
  expect(changes).toHaveLength(0)
  observer.disconnect()
  view.unmount()
  saveIconAppearance({ defaults: null, overrides: {} })
})
