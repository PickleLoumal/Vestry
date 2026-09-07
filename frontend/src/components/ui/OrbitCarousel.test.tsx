import '@testing-library/jest-dom/vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { StrictMode, useState } from 'react'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OrbitCarousel } from './OrbitCarousel'

let frames: Map<number, FrameRequestCallback>
let nextFrame: number
let media: EventTarget & { matches: boolean }
let resizeCallbacks: Set<ResizeObserverCallback>
let intersectionCallbacks: Set<IntersectionObserverCallback>
let containerWidth: number
let containerHeight: number
let hidden: boolean

function advance(time: number) {
  act(() => {
    const pending = [...frames.values()]
    frames.clear()
    pending.forEach((callback) => callback(time))
  })
}

function intersect(isIntersecting: boolean) {
  act(() => {
    intersectionCallbacks.forEach((callback) =>
      callback([{ isIntersecting } as IntersectionObserverEntry], {} as IntersectionObserver)
    )
  })
}

function cards() {
  return ['a', 'b', 'c', 'd'].map((key) => <span key={key}>{key}</span>)
}

function firstCard(container: HTMLElement) {
  return container.querySelector<HTMLElement>('.orbit-carousel__item') as HTMLElement
}

beforeEach(() => {
  frames = new Map()
  nextFrame = 0
  resizeCallbacks = new Set()
  intersectionCallbacks = new Set()
  containerWidth = 600
  containerHeight = 420
  hidden = false
  media = Object.assign(new EventTarget(), { matches: false })
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => media)
  )
  vi.stubGlobal(
    'requestAnimationFrame',
    vi.fn((callback: FrameRequestCallback) => {
      frames.set(++nextFrame, callback)
      return nextFrame
    })
  )
  vi.stubGlobal(
    'cancelAnimationFrame',
    vi.fn((id: number) => frames.delete(id))
  )
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => containerWidth)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(() => containerHeight)
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
  vi.stubGlobal(
    'ResizeObserver',
    class {
      private callback: ResizeObserverCallback
      constructor(callback: ResizeObserverCallback) {
        this.callback = callback
        resizeCallbacks.add(callback)
      }
      observe() {}
      disconnect() {
        resizeCallbacks.delete(this.callback)
      }
    }
  )
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      private callback: IntersectionObserverCallback
      constructor(callback: IntersectionObserverCallback) {
        this.callback = callback
        intersectionCallbacks.add(callback)
      }
      observe() {
        this.callback(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          this as unknown as IntersectionObserver
        )
      }
      disconnect() {
        intersectionCallbacks.delete(this.callback)
      }
    }
  )
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('OrbitCarousel', () => {
  it('pauses without polling and resumes from the same phase', () => {
    const { container } = render(<OrbitCarousel>{cards()}</OrbitCarousel>)
    advance(0)
    advance(800)
    const moving = firstCard(container).style.transform
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    expect(frames.size).toBe(0)
    advance(8000)
    expect(firstCard(container).style.transform).toBe(moving)
    fireEvent.click(screen.getByRole('button', { name: 'Play' }))
    advance(9000)
    expect(firstCard(container).style.transform).toBe(moving)
    advance(9100)
    expect(firstCard(container).style.transform).not.toBe(moving)
  })

  it('keeps controlled playback owned by the caller', () => {
    const onPlayingChange = vi.fn()
    const { rerender } = render(
      <OrbitCarousel playing={false} onPlayingChange={onPlayingChange}>
        {cards()}
      </OrbitCarousel>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Play' }))
    expect(onPlayingChange).toHaveBeenCalledWith(true)
    expect(frames.size).toBe(0)
    rerender(
      <OrbitCarousel playing onPlayingChange={onPlayingChange}>
        {cards()}
      </OrbitCarousel>
    )
    expect(frames.size).toBe(1)
  })

  it('honors live reduced-motion changes and disposes listeners', () => {
    media.matches = true
    const remove = vi.spyOn(media, 'removeEventListener')
    const { unmount } = render(<OrbitCarousel>{cards()}</OrbitCarousel>)
    expect(frames.size).toBe(0)
    expect(screen.getByRole('button', { name: 'Motion reduced' })).toBeDisabled()
    act(() => {
      media.matches = false
      media.dispatchEvent(new Event('change'))
    })
    expect(frames.size).toBe(1)
    act(() => {
      media.matches = true
      media.dispatchEvent(new Event('change'))
    })
    expect(frames.size).toBe(0)
    unmount()
    expect(remove).toHaveBeenCalledWith('change', expect.any(Function))
  })

  it('suspends offscreen, hidden, and zero-sized instances without a resume jump', () => {
    const { container } = render(<OrbitCarousel>{cards()}</OrbitCarousel>)
    advance(0)
    advance(500)
    const previous = firstCard(container).style.transform
    intersect(false)
    expect(frames.size).toBe(0)
    hidden = true
    intersect(true)
    expect(frames.size).toBe(0)
    hidden = false
    fireEvent(document, new Event('visibilitychange'))
    advance(100000)
    expect(firstCard(container).style.transform).toBe(previous)
    containerWidth = 0
    act(() => resizeCallbacks.forEach((callback) => callback([], {} as ResizeObserver)))
    expect(frames.size).toBe(0)
    containerWidth = 300
    containerHeight = 210
    act(() => resizeCallbacks.forEach((callback) => callback([], {} as ResizeObserver)))
    expect(container.querySelector<HTMLElement>('.orbit-carousel__scene')?.style.transform).toBe(
      'scale(0.5)'
    )
    expect(frames.size).toBe(1)
  })

  it('cleans up every instance under StrictMode, including pending frame callbacks', () => {
    const { unmount } = render(
      <StrictMode>
        <OrbitCarousel>{cards()}</OrbitCarousel>
        <OrbitCarousel>{cards()}</OrbitCarousel>
      </StrictMode>
    )
    expect(frames.size).toBe(2)
    expect(resizeCallbacks.size).toBe(2)
    expect(intersectionCallbacks.size).toBe(2)
    const pending = [...frames.values()]
    unmount()
    expect(frames.size).toBe(0)
    expect(resizeCallbacks.size).toBe(0)
    expect(intersectionCallbacks.size).toBe(0)
    pending.forEach((callback) => callback(100))
    expect(frames.size).toBe(0)
  })

  it('preserves keyed child state when reordering or changing the number of cards', () => {
    function Counter({ name }: { name: string }) {
      const [value, setValue] = useState(0)
      return (
        <button type="button" onClick={() => setValue(value + 1)}>
          {name}: {value}
        </button>
      )
    }
    const { rerender } = render(
      <OrbitCarousel>
        <Counter key="a" name="A" />
        <Counter key="b" name="B" />
      </OrbitCarousel>
    )
    fireEvent.click(screen.getByRole('button', { name: 'A: 0' }))
    rerender(
      <OrbitCarousel>
        <Counter key="b" name="B" />
        <Counter key="a" name="A" />
        <Counter key="c" name="C" />
      </OrbitCarousel>
    )
    expect(screen.getByRole('button', { name: 'A: 1' })).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(3)
    expect(frames.size).toBe(1)
  })

  it('does not animate empty or single-card content; added cards start normally', () => {
    const { rerender } = render(<OrbitCarousel>{null}</OrbitCarousel>)
    expect(frames.size).toBe(0)
    rerender(
      <OrbitCarousel>
        <span>Only</span>
      </OrbitCarousel>
    )
    expect(frames.size).toBe(0)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    rerender(<OrbitCarousel>{cards()}</OrbitCarousel>)
    expect(frames.size).toBe(1)
  })

  it('pauses for keyboard focus and optional hover while retaining child interaction', () => {
    render(
      <OrbitCarousel pauseOnHover>
        <button type="button">Open</button>
        <span>Other</span>
      </OrbitCarousel>
    )
    const action = screen.getByRole('button', { name: 'Open' })
    fireEvent.focusIn(action)
    expect(frames.size).toBe(0)
    fireEvent.focusOut(action, { relatedTarget: document.body })
    expect(frames.size).toBe(1)
    const carousel = action.closest('.orbit-carousel') as HTMLElement
    fireEvent.pointerEnter(carousel, { pointerType: 'mouse' })
    expect(frames.size).toBe(0)
    fireEvent.pointerEnter(screen.getByRole('button', { name: 'Pause' }), { pointerType: 'mouse' })
    expect(frames.size).toBe(0)
    fireEvent.pointerLeave(carousel)
    expect(frames.size).toBe(1)
  })

  it('releases the focus pause when a focused card is removed', () => {
    const { rerender } = render(
      <OrbitCarousel>
        <button key="open" type="button">
          Open
        </button>
        <span key="a">A</span>
        <span key="b">B</span>
      </OrbitCarousel>
    )
    act(() => screen.getByRole('button', { name: 'Open' }).focus())
    expect(frames.size).toBe(0)
    rerender(
      <OrbitCarousel>
        <span key="a">A</span>
        <span key="b">B</span>
      </OrbitCarousel>
    )
    expect(frames.size).toBe(1)
  })

  it('applies live speed and direction changes without resetting the current phase', () => {
    const { container, rerender } = render(
      <OrbitCarousel duration={8} direction="clockwise">
        {cards()}
      </OrbitCarousel>
    )
    advance(0)
    advance(1000)
    const before = firstCard(container).style.transform
    rerender(
      <OrbitCarousel duration={4} direction="counterclockwise">
        {cards()}
      </OrbitCarousel>
    )
    expect(firstCard(container).style.transform).toBe(before)
    expect(frames.size).toBe(1)
    advance(2000)
    advance(2500)
    // A half-second at twice the speed in reverse returns to the starting angle.
    expect(firstCard(container).style.transform).toContain('translate3d(0px, 17px, 0)')
  })

  it('renders on the server without browser globals or scheduling animation', () => {
    vi.stubGlobal('window', undefined)
    vi.stubGlobal('document', undefined)
    expect(renderToString(<OrbitCarousel>{cards()}</OrbitCarousel>)).toContain('Rotating cards')
    expect(frames.size).toBe(0)
    vi.unstubAllGlobals()
  })
})
