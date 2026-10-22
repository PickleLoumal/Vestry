import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { VestryIcon } from './VestryIcon'
import { NavigationIcon } from './NavigationIcon'
import data from './vestryInlineData.json'
import { VESTRY_ICON_CATALOG } from './vestryIconCatalog'
import offsets from './vestryOpticalOffsets.json'
import audit from './geometry-audit/edition52.json'

vi.mock('next-themes', () => ({ useTheme: () => ({ resolvedTheme: 'dark' }) }))

describe('VestryIcon', () => {
  it('renders actual themed SVG paths and gradients without external image references', () => {
    const { container } = render(<VestryIcon usage="category" name="housing" label="Housing" />)
    const icon = screen.getByRole('img', { name: 'Housing' })
    expect(icon.tagName.toLowerCase()).toBe('svg')
    expect(icon).toHaveAttribute('data-vestry-appearance', 'dark')
    expect(icon.querySelector('path')).not.toBeNull()
    expect(icon.querySelector('linearGradient')).not.toBeNull()
    expect(container.querySelector('image, img')).toBeNull()
    expect(icon.style.backgroundImage).toBe('')
  })
  it('inherits monochrome color, preserves mask luminance and supports appearance override', () => {
    const { container } = render(<VestryIcon usage="category" name="pencil" mode="monochrome" appearance="light" size={15} />)
    const icon = container.querySelector('svg')!
    expect(icon).toHaveAttribute('data-vestry-appearance', 'light')
    expect(icon.querySelector('path[stroke="currentColor"]')).not.toBeNull()
    expect(icon.querySelector('mask rect')).toHaveAttribute('fill', 'white')
    expect(icon).toHaveAttribute('width', '15')
    expect(icon.style.width).toBe('')
    expect(icon).toHaveAttribute('aria-hidden', 'true')
  })
  it('lets class and container CSS size artwork while keeping explicit style overrides', () => {
    const { container } = render(<>
      <VestryIcon usage="category" name="ui_file_csv" size={16} className="size-6" />
      <NavigationIcon icon="ui_book_open" size={16} className="size-5" />
      <VestryIcon usage="category" name="social" size={16} style={{ width: 30, height: 30 }} />
    </>)
    const icons = container.querySelectorAll('svg')
    for (const icon of [...icons].slice(0, 2)) {
      expect(icon).toHaveAttribute('width', '16')
      expect(icon).toHaveAttribute('height', '16')
      expect(icon.style.width).toBe('')
      expect(icon.style.height).toBe('')
    }
    expect(icons[2].style.width).toBe('30px')
    expect(icons[2].style.height).toBe('30px')
  })
  it('uses category color only for monochrome rendering, including saved appearance', () => {
    const appearance = { mode: 'monochrome' as const, paint: 'gradient' as const, customColors: false, angle: 90, colors: { primary: ['#000000', '#ffffff'] as [string, string], secondary: ['#000000', '#ffffff'] as [string, string], tertiary: ['#000000', '#ffffff'] as [string, string] } }
    const { container, rerender } = render(<VestryIcon usage="category" name="shopping" monochromeColor="#518568" previewAppearance={appearance} />)
    expect(container.querySelector('svg')!.style.color).toBe('rgb(81, 133, 104)')
    expect(container.querySelector('path[stroke="currentColor"]')).not.toBeNull()
    rerender(<VestryIcon usage="category" name="shopping" monochromeColor="#123456" previewAppearance={appearance} />)
    expect(container.querySelector('svg')!.style.color).toBe('rgb(18, 52, 86)')
    rerender(<VestryIcon usage="category" name="shopping" monochromeColor="#123456" previewAppearance={{ ...appearance, mode: 'multicolor' }} />)
    expect(container.querySelector('svg')!.style.color).toBe('')
    expect(container.querySelector('path[stroke^="url("]')).not.toBeNull()
  })
  it('isolates all gradient and mask references between repeated instances', () => {
    const { container } = render(<><VestryIcon usage="category" name="pencil" /><VestryIcon usage="category" name="pencil" /></>)
    const ids = [...container.querySelectorAll('[id]')].map((node) => node.id)
    expect(new Set(ids).size).toBe(ids.length)
    for (const svg of container.querySelectorAll('svg')) {
      const localIds = new Set([...svg.querySelectorAll('[id]')].map((node) => node.id))
      for (const node of svg.querySelectorAll('*')) {
        for (const attr of node.attributes) {
          for (const match of attr.value.matchAll(/url\(#([^)]+)\)/g)) expect(localIds.has(match[1])).toBe(true)
        }
      }
    }
  })
  it('retains the navigation pencil stroke correction inline', () => {
    const { container } = render(<NavigationIcon icon="pencil" size={16} />)
    expect(container.querySelector('path')).toHaveAttribute('stroke-width', '1.462')
    expect(container.querySelector('svg')!.style.backgroundImage).toBe('')
  })
  it('centers the lifestyle silhouette without changing its size', () => {
    const { container } = render(<VestryIcon usage="category" name="lifestyle" size={20} />)
    expect(container.querySelector('svg > g')).toHaveAttribute('transform', 'translate(0 1.3925)')
    expect(container.querySelector('svg')).toHaveAttribute('width', '20')
  })
})

it('includes every library variant with self-contained SVG references', () => {
  expect(Object.keys(data.icons)).toHaveLength(VESTRY_ICON_CATALOG.length * 10 + 2)
  for (const icon of VESTRY_ICON_CATALOG) {
    for (const mode of ['automatic', 'monochrome', 'hierarchical', 'palette', 'multicolor']) {
      for (const theme of ['light', 'dark']) {
        expect(data.icons).toHaveProperty(`${mode}/${theme}/${icon.id}`)
      }
    }
  }
  const nodes = data.nodes as [string, Record<string, unknown>, number[]][]
  for (const root of Object.values(data.icons)) {
    const ids = new Set<string>()
    const references: string[] = []
    const visit = (index: number) => {
      const [tag, props, children] = nodes[index]
      expect(['svg', 'g', 'defs', 'path', 'rect', 'mask', 'clipPath', 'linearGradient', 'stop']).toContain(tag)
      if (typeof props.id === 'string') ids.add(props.id)
      for (const value of Object.values(props)) {
        if (typeof value !== 'string') continue
        for (const match of value.matchAll(/url\(#([^)]+)\)/g)) references.push(match[1])
      }
      children.forEach(visit)
    }
    visit(root)
    for (const ref of references) expect(ids.has(ref)).toBe(true)
  }
})


it('keeps audited corrections translation-only and inside the canvas', () => {
  expect(Object.keys(offsets)).toHaveLength(23)
  for (const row of audit.rows.filter((row) => row.decision === 'translation')) {
    const offset = offsets[row.name as keyof typeof offsets]
    for (let axis = 0; axis < 2; axis++) {
      const start = row.bounds[axis] + offset[axis]
      const end = row.bounds[axis + 2] + offset[axis]
      expect(start).toBeGreaterThanOrEqual(0)
      expect(end).toBeLessThanOrEqual(24)
      if (offset[axis]) expect(Math.abs((start + end) / 2 - 12)).toBeLessThan(0.05)
    }
  }
})

it('keeps rendering when a runtime icon ID is unavailable', () => {
  // Simulate a stale persisted identifier or a hot-reload mismatch.
  const { container } = render(<VestryIcon usage="category" name={'missing-icon' as import('./vestryIconCatalog').VestryIconName} />)
  expect(container.querySelector('svg path')).not.toBeNull()
})

it('renders the authored dark palette exactly and retains distinct gradient endpoints', () => {
  const { container, rerender } = render(<VestryIcon usage="category" name="housing" appearance="dark" respectPreference={false} />)
  const stops = () => [...container.querySelectorAll('stop')].map((stop) => stop.getAttribute('stop-color'))
  expect(stops()).toEqual(['#c4d3cd', '#a2b5aa'])
  rerender(<VestryIcon usage="category" name="housing" appearance="light" respectPreference={false} />)
  expect(stops()).not.toContain('#c4d3cd')
  expect(new Set(stops()).size).toBe(2)
})

it('keeps all navigation artwork monochrome and inheriting row color', () => {
  const { container } = render(<><NavigationIcon icon="housing" inheritColor /><NavigationIcon icon="housing" /></>)
  const icons = container.querySelectorAll('svg')
  expect(icons[0]).toHaveAttribute('data-vestry-mode', 'monochrome')
  expect(icons[0].querySelector('path')).toHaveAttribute('stroke', 'currentColor')
  expect(icons[1]).toHaveAttribute('data-vestry-mode', 'monochrome')
  expect(icons[1].querySelector('path')).toHaveAttribute('stroke', 'currentColor')
})


it.each(['automatic', 'monochrome', 'hierarchical', 'palette', 'multicolor'] as const)('keeps navigation pencil weight consistent in %s', (mode) => {
  const { container, rerender } = render(<VestryIcon usage="category" name="pencil" mode={mode} opticalVariant="navigation" respectPreference={false} appearance="light" />)
  for (const theme of ['light', 'dark'] as const) {
    rerender(<VestryIcon usage="category" name="pencil" mode={mode} opticalVariant="navigation" respectPreference={false} appearance={theme} />)
    const strokes = container.querySelectorAll('[stroke-width]')
    expect(strokes.length).toBeGreaterThan(0)
    for (const stroke of strokes) expect(stroke).toHaveAttribute('stroke-width', '1.72')
  }
  rerender(<VestryIcon usage="category" name="pencil" mode={mode} respectPreference={false} />)
  expect(container.querySelector('[stroke-width]')).toHaveAttribute('stroke-width', '2.15')
})
