import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const motionProps = vi.hoisted(() => new Map<string, Record<string, any>>())
vi.mock('framer-motion', async () => {
  const { forwardRef } = await import('react')
  return {
    useReducedMotion: () => false,
    motion: {
      div: forwardRef<HTMLDivElement, Record<string, any>>((props, ref) => {
        const {
          animate,
          transition,
          initial,
          drag,
          dragSnapToOrigin,
          dragMomentum,
          dragTransition,
          dragConstraints,
          dragElastic,
          whileDrag,
          onDragStart,
          onDragEnd,
          style,
          ...dom
        } = props
        if (props['data-proposal-item']) motionProps.set(props['data-proposal-item'], props)
        return (
          <div
            {...dom}
            ref={ref}
            data-motion-target={JSON.stringify(animate)}
            style={{
              ...style,
              ...(animate?.height !== undefined ? { height: animate.height } : {}),
            }}
          />
        )
      }),
    },
  }
})

import { ProposalCardCarousel } from './ProposalCardCarousel'

const items = [
  { item_id: 'a', height: 100 },
  { item_id: 'b', height: 160 },
  { item_id: 'c', height: 120 },
  { item_id: 'd', height: 140 },
]
const renderItem = (item: (typeof items)[number]) => (
  <button type="button" data-height={item.height}>
    {item.item_id}
  </button>
)
const base = {
  items,
  ariaLabel: 'Subscriptions',
  itemLabel: (item: (typeof items)[number]) => item.item_id,
  renderItem,
}

describe('ProposalCardCarousel interaction', () => {
  beforeEach(() => {
    motionProps.clear()
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function () {
      return Number(this.querySelector('[data-height]')?.getAttribute('data-height') ?? 0)
    })
  })
  afterEach(() => vi.restoreAllMocks())

  it('expands vertically by each natural card height and leaves page scrolling available', () => {
    const { container } = render(<ProposalCardCarousel {...base} expandOnHover />)
    const stage = container.querySelector('[data-expanded]') as HTMLElement
    expect(stage).toHaveStyle({ height: '132px' })
    expect(items.map((item) => motionProps.get(item.item_id)?.animate.height)).toEqual([
      100, 100, 100, 100,
    ])
    expect(screen.getAllByRole('button')).toHaveLength(1)
    fireEvent.pointerEnter(stage)
    expect(stage).toHaveStyle({ height: '568px' })
    expect(items.map((item) => motionProps.get(item.item_id)?.animate.height)).toEqual([
      100, 160, 120, 140,
    ])
    expect(items.map((item) => motionProps.get(item.item_id)?.animate.y)).toEqual([
      0, 116, 292, 428,
    ])
    expect(screen.getAllByRole('button')).toHaveLength(4)
    const wheel = new WheelEvent('wheel', { deltaY: 100, bubbles: true, cancelable: true })
    fireEvent(stage, wheel)
    expect(wheel.defaultPrevented).toBe(false)
    fireEvent.pointerLeave(stage)
    expect(stage).toHaveStyle({ height: '132px' })
    expect(screen.getAllByRole('button')).toHaveLength(1)
  })

  it('keeps the stack expanded while keyboard focus moves between cards', () => {
    const { container } = render(<ProposalCardCarousel {...base} expandOnHover />)
    const stage = container.querySelector('[data-expanded]') as HTMLElement
    act(() => screen.getByRole('button', { name: 'a' }).focus())
    expect(stage).toHaveAttribute('data-expanded', 'true')
    act(() => screen.getByRole('button', { name: 'b' }).focus())
    expect(stage).toHaveAttribute('data-expanded', 'true')
    act(() => (document.activeElement as HTMLElement).blur())
    expect(stage).toHaveAttribute('data-expanded', 'false')
  })

  it('switches only once after dragging and does not hand horizontal displacement to the new card', () => {
    const { container } = render(<ProposalCardCarousel {...base} />)
    const stage = container.querySelector('[data-expanded]') as HTMLElement
    const first = motionProps.get('a')!
    expect(first.style.x).toBeUndefined()
    expect(first.animate.x).toBeUndefined()
    expect(first.dragSnapToOrigin).toBe(true)
    act(() => first.onDragStart())
    fireEvent.wheel(stage, { deltaY: 100 })
    expect(screen.getByRole('tab', { name: 'a' })).toHaveAttribute('aria-selected', 'true')
    act(() => first.onDragEnd({}, { offset: { x: 80, y: 0 } }))
    expect(screen.getByRole('tab', { name: 'b' })).toHaveAttribute('aria-selected', 'true')
    expect(motionProps.get('b')?.style.x).toBeUndefined()
    expect(motionProps.get('b')?.animate.x).toBeUndefined()
    fireEvent.click(container.querySelector('[data-proposal-item="a"]') as HTMLElement)
    expect(screen.getByRole('tab', { name: 'b' })).toHaveAttribute('aria-selected', 'true')
    fireEvent.pointerDown(stage)
    fireEvent.click(container.querySelector('[data-proposal-item="c"]') as HTMLElement)
    expect(screen.getByRole('tab', { name: 'c' })).toHaveAttribute('aria-selected', 'true')
  })

  it('does not steal wheel scroll while editing disables carousel navigation', () => {
    const { container } = render(<ProposalCardCarousel {...base} navigationDisabled />)
    const wheel = new WheelEvent('wheel', { deltaY: 100, bubbles: true, cancelable: true })
    fireEvent(container.querySelector('[data-expanded]') as HTMLElement, wheel)
    expect(wheel.defaultPrevented).toBe(false)
    expect(screen.getByRole('tab', { name: 'a' })).toHaveAttribute('aria-selected', 'true')
  })
})
