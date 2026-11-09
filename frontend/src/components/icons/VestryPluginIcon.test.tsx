import { composeStories } from '@storybook/react-vite'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { VestryIcon } from './VestryIcon'
import * as stories from './VestryPluginIcon.stories'

vi.mock('next-themes', () => ({ useTheme: () => ({ resolvedTheme: 'dark' }) }))

const { Selected, ModesAndAppearances, Interface, Sizes, Edition62Comparison } =
  composeStories(stories)

describe('Plugin icon Storybook integration', () => {
  it('previews the selected artwork independently of the surrounding app theme', () => {
    render(<Selected />)
    const icon = screen.getByRole('img', { name: 'Plugins' })
    expect(icon).toHaveAttribute('data-vestry-appearance', 'light')
    expect(icon).toHaveAttribute('data-vestry-mode', 'multicolor')
    expect(icon.querySelectorAll('rect')).toHaveLength(4)
    expect(icon.querySelector('image, img')).toBeNull()
    expect(
      [...icon.querySelectorAll('stop')].map((stop) => stop.getAttribute('stop-color'))
    ).toEqual(['#77909d', '#4e6a77', '#b29a7e', '#8e7456'])
  })

  it('renders all modes and appearances together without colliding paint references', () => {
    const { container } = render(<ModesAndAppearances />)
    const icons = [...container.querySelectorAll('svg')]
    expect(icons).toHaveLength(10)
    const ids = [...container.querySelectorAll('[id]')].map((node) => node.id)
    expect(new Set(ids).size).toBe(ids.length)
    for (const icon of icons) {
      expect(icon.querySelectorAll('rect')).toHaveLength(4)
      const localIds = new Set([...icon.querySelectorAll('[id]')].map((node) => node.id))
      for (const node of icon.querySelectorAll('*')) {
        for (const attribute of node.attributes) {
          for (const match of attribute.value.matchAll(/url\(#([^)]+)\)/g)) {
            expect(localIds.has(match[1])).toBe(true)
          }
        }
      }
    }
  })

  it('follows the existing interface color and weight contract', () => {
    const { container } = render(<Interface />)
    const icon = container.querySelector('svg')
    expect(icon).toHaveAttribute('data-vestry-mode', 'monochrome')
    expect(icon).toHaveAttribute('aria-hidden', 'true')
    for (const rectangle of container.querySelectorAll('rect')) {
      expect(rectangle).toHaveAttribute('stroke', 'currentColor')
      expect(Number(rectangle.getAttribute('stroke-width'))).toBeCloseTo(2.15 * 0.85, 4)
    }
  })

  it('lets each semantic module use the shared custom color controls', () => {
    const { container } = render(
      <VestryIcon
        name="ui_plugins"
        usage="category"
        respectPreference={false}
        appearance="light"
        previewAppearance={{
          mode: 'palette',
          paint: 'solid',
          customColors: true,
          angle: 90,
          colors: {
            primary: ['#112233', '#334455'],
            secondary: ['#665544', '#887766'],
            tertiary: ['#abcdef', '#fedcba'],
          },
        }}
      />
    )
    expect(
      [...container.querySelectorAll('stop')].map((stop) => stop.getAttribute('stop-color'))
    ).toEqual(['#112233', '#112233', '#665544', '#665544'])
  })

  it('keeps the scale and peer comparison stories renderable', () => {
    const { container, rerender } = render(<Sizes />)
    expect(
      [...container.querySelectorAll('svg')].map((icon) => icon.getAttribute('width'))
    ).toEqual(['16', '20', '24', '32', '48', '96'])
    rerender(<Edition62Comparison />)
    expect(container.querySelectorAll('svg')).toHaveLength(4)
    expect(container.querySelector('[data-vestry-icon="ui_plugins"] rect')).not.toBeNull()
  })
})
