import { fireEvent, render } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TransactionArrivalMotion } from './TransactionArrivalMotion'

let viewportOffset = 0
const animations: {
  id: string
  frames: Keyframe[]
  options: KeyframeAnimationOptions
  cancel: ReturnType<typeof vi.fn>
}[] = []
const originalAnimate = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'animate')
function List({ ids }: { ids: string[] }) {
  const listRef = useRef<HTMLUListElement>(null)
  return (
    <>
      <TransactionArrivalMotion rows={ids.map((id) => ({ id }))} listRef={listRef} />
      <ul ref={listRef}>
        {ids.map((id) => (
          <li key={id} data-transaction-id={id}>
            <button type="button" onPointerDown={(event) => event.stopPropagation()}>
              {id}
            </button>
          </li>
        ))}
      </ul>
    </>
  )
}
beforeEach(() => {
  animations.length = 0
  viewportOffset = 0
  Object.defineProperty(HTMLElement.prototype, 'animate', {
    configurable: true,
    value(this: HTMLElement, frames: Keyframe[], options: KeyframeAnimationOptions) {
      const cancel = vi.fn()
      animations.push({ id: this.dataset.transactionId!, frames, options, cancel })
      return { cancel, addEventListener: vi.fn() }
    },
  })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement
  ) {
    const index = this.parentElement ? Array.from(this.parentElement.children).indexOf(this) : 0
    const top = viewportOffset + index * 44
    return {
      top,
      bottom: top + 44,
      height: 44,
      left: 0,
      right: 500,
      width: 500,
      x: 0,
      y: top,
      toJSON: () => ({}),
    }
  })
})
afterEach(() => {
  if (originalAnimate) Object.defineProperty(HTMLElement.prototype, 'animate', originalAnimate)
  else Reflect.deleteProperty(HTMLElement.prototype, 'animate')
  vi.restoreAllMocks()
})

describe('transaction arrivals', () => {
  it('does not animate initial rows or a metadata-only refresh', () => {
    const view = render(<List ids={['A', 'B']} />)
    expect(animations).toHaveLength(0)
    view.rerender(<List ids={['A', 'B']} />)
    expect(animations).toHaveLength(0)
  })

  it('reveals an inserted row once and shifts existing rows from the immediate pre-commit position', () => {
    const view = render(<List ids={['A', 'B']} />)
    viewportOffset = 120
    view.rerender(<List ids={['C', 'A', 'B']} />)
    expect(animations.map(({ id }) => id)).toEqual(['C', 'C', 'A', 'B'])
    expect(animations[0].frames).toEqual([
      { clipPath: 'inset(0 0 100% 0)' },
      { clipPath: 'inset(0)' },
    ])
    expect(animations[1].options).toEqual({
      duration: 250,
      delay: 75,
      easing: 'ease-out',
      fill: 'backwards',
    })
    for (const animation of animations.slice(2)) {
      expect(animation.frames).toEqual([
        { transform: 'translateY(-44px)' },
        { transform: 'translateY(0)' },
      ])
    }
  })

  it('observes pill input even when the pill stops propagation and skips the resulting arrival', () => {
    const view = render(<List ids={['A', 'B']} />)
    fireEvent.pointerDown(view.getByRole('button', { name: 'A' }))
    view.rerender(<List ids={['C', 'A', 'B']} />)
    expect(animations).toHaveLength(0)
  })

  it('suppresses bulk replacement and visible-row removal', () => {
    const view = render(<List ids={['A', 'B']} />)
    view.rerender(<List ids={['C', 'A']} />)
    expect(animations).toHaveLength(0)
    view.rerender(<List ids={[...Array.from({ length: 11 }, (_, i) => `new-${i}`), 'C', 'A']} />)
    expect(animations).toHaveLength(0)
  })

  it('cancels running shifts, without cancelling the arrival fade, on the next user-driven update', () => {
    const view = render(<List ids={['A', 'B']} />)
    view.rerender(<List ids={['C', 'A', 'B']} />)
    fireEvent.pointerDown(view.getByRole('button', { name: 'A' }))
    view.rerender(<List ids={['C', 'A', 'B']} />)
    expect(animations).toHaveLength(4)
    expect(animations[0].cancel).not.toHaveBeenCalled()
    expect(animations[1].cancel).not.toHaveBeenCalled()
    expect(animations[2].cancel).toHaveBeenCalledOnce()
    expect(animations[3].cancel).toHaveBeenCalledOnce()
  })
})
