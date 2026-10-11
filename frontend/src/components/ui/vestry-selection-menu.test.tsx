import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { VestrySelectionMenuCascade } from './vestry-selection-menu'

afterEach(() => vi.unstubAllGlobals())

describe('VestrySelectionMenuCascade', () => {
  it.each([
    { width: 210, expectedSide: 'left-full' },
    { width: 360, expectedSide: 'right-full' },
  ])('positions a $width px panel using its measured width', ({ width, expectedSide }) => {
    vi.stubGlobal('innerWidth', 900)
    const container = document.createElement('div')
    document.body.appendChild(container)
    vi.spyOn(HTMLElement.prototype, 'offsetParent', 'get').mockReturnValue(container)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: HTMLElement
    ) {
      return this === container
        ? new DOMRect(400, 100, 210, 100)
        : new DOMRect(626, 100, width, 250)
    })
    render(
      <VestrySelectionMenuCascade aria-label="Help options">Help</VestrySelectionMenuCascade>,
      { container }
    )
    expect(screen.getByLabelText('Help options')).toHaveClass(expectedSide)
  })
})
