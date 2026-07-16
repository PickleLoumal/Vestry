import { render, screen } from '@testing-library/react'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { Shimmer, computeShimmerSpread } from '../shimmer'

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn(() => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  })
  Object.defineProperty(HTMLElement.prototype, 'animate', {
    configurable: true,
    value: vi.fn(() => ({ cancel: vi.fn() })),
  })
})

describe('computeShimmerSpread', () => {
  it('keeps short labels proportional', () => {
    expect(computeShimmerSpread('Thinking', 2)).toBe(16)
  })

  it('caps spread for long summary labels', () => {
    expect(
      computeShimmerSpread(
        'Ledger habit: 1/1 similar rows used account 汇丰One(3197); category 餐饮 (1 hits). Strong default.',
        2
      )
    ).toBe(72)
  })
})

describe('Shimmer', () => {
  it('keeps its transparent text rendering contract when callers provide a text color', () => {
    render(
      <Shimmer as="span" className="text-zinc-400">
        Loading
      </Shimmer>
    )

    const shimmer = screen.getByText('Loading')
    expect(shimmer).toHaveClass('text-transparent')
    expect(shimmer).not.toHaveClass('text-zinc-400')
  })
})
