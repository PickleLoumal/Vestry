import { act, render, screen } from '@testing-library/react'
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
  it('keeps one current label and fades the inaccessible old label beneath a moving soft edge', () => {
    const animate = vi.mocked(HTMLElement.prototype.animate)
    animate.mockClear()
    const view = render(
      <Shimmer as="span" cadenced>
        研究上下文
      </Shimmer>
    )
    const host = view.container.firstElementChild
    const ink = screen.getByText('研究上下文')

    view.rerender(
      <Shimmer as="span" cadenced>
        调整标题动态过渡
      </Shimmer>
    )
    expect(view.container.firstElementChild).toBe(host)
    expect(screen.getByText('调整标题动态过渡')).toBe(ink)
    expect(screen.getByText('研究上下文')).toHaveAttribute('inert')
    expect(screen.getByText('研究上下文')).toHaveAttribute('aria-hidden', 'true')
    expect(ink.parentElement).toHaveAttribute('data-status-reveal', 'sweep')
    expect(animate).toHaveBeenCalledWith(
      [
        { maskPosition: '100% 50%', opacity: 0, offset: 0 },
        { opacity: 1, offset: 0.2 },
        { maskPosition: '0% 50%', offset: 0.74 },
        { maskPosition: '0% 50%', opacity: 1, offset: 1 },
      ],
      expect.objectContaining({ duration: 1000 })
    )
    expect(animate).toHaveBeenCalledWith(
      [{ opacity: 1 }, { opacity: 0 }],
      expect.objectContaining({ duration: 200 })
    )
    const revealAnimation = () => {
      const index = animate.mock.calls.findLastIndex(
        ([frames]) => Array.isArray(frames) && frames[0]?.maskPosition !== undefined
      )
      return animate.mock.results[index].value as Animation
    }
    const oldAnimation = revealAnimation()
    const finishOld = oldAnimation.onfinish

    view.rerender(
      <Shimmer as="span" cadenced>
        核对归组
      </Shimmer>
    )
    expect(view.container.querySelectorAll('[data-status-outgoing]')).toHaveLength(1)
    expect(view.container.querySelector('[data-status-outgoing]')).toHaveTextContent(
      '调整标题动态过渡'
    )
    expect(oldAnimation.cancel).toHaveBeenCalled()
    act(() => finishOld?.call(oldAnimation, {} as AnimationPlaybackEvent))
    expect(ink.parentElement).toHaveAttribute('data-status-reveal', 'sweep')
    const lastAnimation = revealAnimation()
    act(() => lastAnimation.onfinish?.call(lastAnimation, {} as AnimationPlaybackEvent))
    expect(view.container.querySelector('[data-status-outgoing]')).toBeNull()
    expect(ink.parentElement).toHaveAttribute('data-status-reveal', 'steady')
  })

  it('starts a replacement and its light sweep together, then keeps only the next scheduled sweep', () => {
    vi.useFakeTimers()
    const animate = vi.mocked(HTMLElement.prototype.animate)
    const sweeps = () =>
      animate.mock.calls.filter(
        ([frames]) => Array.isArray(frames) && frames[0]?.backgroundPosition !== undefined
      )
    animate.mockClear()
    try {
      const title = (text: string) => <Shimmer cadenced>{text}</Shimmer>
      const view = render(title('准备'))
      expect(sweeps()).toHaveLength(1)
      act(() => vi.advanceTimersByTime(300))
      view.rerender(title('核对标题'))
      expect(sweeps()).toHaveLength(2)
      expect(sweeps()[1][1]).toEqual(
        expect.objectContaining({ duration: 1000, easing: 'steps(48, end)' })
      )
      view.rerender(title('核对标题过渡'))
      act(() => vi.advanceTimersByTime(3999))
      expect(sweeps()).toHaveLength(2)
      act(() => vi.advanceTimersByTime(1))
      expect(sweeps()).toHaveLength(3)
      view.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('extends a live title in place and crossfades the generic waiting title', () => {
    const animate = vi.mocked(HTMLElement.prototype.animate)
    animate.mockClear()
    const view = render(
      <Shimmer as="span" cadenced>
        调整标题
      </Shimmer>
    )
    const original = screen.getByText('调整标题')
    animate.mockClear()
    view.rerender(
      <Shimmer as="span" cadenced>
        调整标题动态过渡
      </Shimmer>
    )
    expect(screen.getByText('调整标题动态过渡')).toBe(original)
    expect(view.container.querySelector('[data-status-outgoing]')).toBeNull()
    expect(animate).not.toHaveBeenCalled()
    view.rerender(
      <Shimmer as="span" cadenced fallback>
        Thinking
      </Shimmer>
    )
    expect(original.parentElement).toHaveAttribute('data-status-reveal', 'fade')
    expect(animate).toHaveBeenCalledWith([{ opacity: 0 }, { opacity: 1 }], expect.anything())
  })

  it('renders settled history changes immediately', () => {
    const animate = vi.mocked(HTMLElement.prototype.animate)
    animate.mockClear()
    const view = render(<Shimmer active={false}>已检查</Shimmer>)
    view.rerender(<Shimmer active={false}>已核对</Shimmer>)
    expect(screen.getByText('已核对')).toHaveAttribute('data-status-current')
    expect(view.container.querySelector('[data-status-outgoing]')).toBeNull()
    expect(animate).not.toHaveBeenCalled()
  })

  it('clears an in-flight handoff immediately when reduced motion is turned on', () => {
    let reduced = false
    const changes = new EventTarget()
    const settings = window.matchMedia('(prefers-reduced-motion: reduce)')
    const override = vi.spyOn(window, 'matchMedia').mockReturnValue({
      ...settings,
      get matches() {
        return reduced
      },
      addEventListener: changes.addEventListener.bind(changes),
      removeEventListener: changes.removeEventListener.bind(changes),
    })
    try {
      const view = render(
        <Shimmer as="span" cadenced>
          调整标题
        </Shimmer>
      )
      view.rerender(
        <Shimmer as="span" cadenced>
          检查过渡
        </Shimmer>
      )
      expect(view.container.querySelector('[data-status-outgoing]')).not.toBeNull()
      act(() => {
        reduced = true
        changes.dispatchEvent(new Event('change'))
      })
      expect(view.container.querySelector('[data-status-outgoing]')).toBeNull()
      expect(screen.getByText('检查过渡').parentElement).toHaveAttribute(
        'data-status-reveal',
        'steady'
      )
      expect(screen.getByText('检查过渡')).not.toHaveClass('text-transparent')
    } finally {
      override.mockRestore()
    }
  })

  it('keeps the sweep clock when the live label changes', () => {
    vi.useFakeTimers()
    const animate = vi.mocked(HTMLElement.prototype.animate)
    animate.mockClear()
    try {
      const label = (text: string) => (
        <Shimmer cadenced textSwapOnChange={false}>
          {text}
        </Shimmer>
      )
      const view = render(label('Assembling context'))
      act(() => vi.advanceTimersByTime(500))
      view.rerender(label('Checking the ledger'))
      act(() => vi.advanceTimersByTime(100))
      expect(animate).toHaveBeenCalledTimes(1)
      expect(screen.getByText('Checking the ledger')).toBeVisible()
      view.unmount()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the latest label immediately and skips Web Animations in reduced motion', () => {
    const match = vi.mocked(window.matchMedia)
    const settings = match('(prefers-reduced-motion: reduce)')
    const override = vi.spyOn(window, 'matchMedia').mockReturnValue({ ...settings, matches: true })
    const animate = vi.mocked(HTMLElement.prototype.animate)
    animate.mockClear()
    try {
      const view = render(<Shimmer>Assembling context</Shimmer>)
      view.rerender(<Shimmer>Checking the ledger</Shimmer>)
      expect(screen.getByText('Checking the ledger')).toBeVisible()
      expect(animate).not.toHaveBeenCalled()
    } finally {
      override.mockRestore()
    }
  })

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
