import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { HeightReveal } from './HeightReveal'

const settings = vi.hoisted(() => ({ reduced: false }))
vi.mock('framer-motion', async (original) => ({
  ...(await original<typeof import('framer-motion')>()),
  useReducedMotion: () => settings.reduced,
}))
let resize: ResizeObserverCallback
let animations: {
  currentTime: number
  cancel: ReturnType<typeof vi.fn>
  onfinish: (() => void) | null
}[]
let animate: ReturnType<typeof vi.fn>
beforeEach(() => {
  settings.reduced = false
  animations = []
  animate = vi.fn(() => {
    const animation = { currentTime: 0, cancel: vi.fn(), onfinish: null as (() => void) | null }
    animations.push(animation)
    return animation
  })
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: ResizeObserverCallback) {
        resize = callback
      }
      observe() {}
      disconnect() {}
    }
  )
  Object.defineProperty(HTMLElement.prototype, 'animate', { configurable: true, value: animate })
})
afterEach(() => {
  Reflect.deleteProperty(HTMLElement.prototype, 'animate')
  vi.unstubAllGlobals()
})
function reportHeight(height: number) {
  act(() =>
    resize(
      [{ borderBoxSize: [{ blockSize: height }] } as unknown as ResizeObserverEntry],
      {} as ResizeObserver
    )
  )
}
it('uses cached height and References timing both ways without layout reads', () => {
  const child = <button type="button">Child</button>
  const view = render(
    <HeightReveal open={false} keepMounted>
      {child}
    </HeightReveal>
  )
  reportHeight(440)
  const bounds = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
  const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
  view.rerender(
    <HeightReveal open keepMounted>
      {child}
    </HeightReveal>
  )
  expect(animate).toHaveBeenLastCalledWith(
    [
      { height: '0px', opacity: 0 },
      { height: '440px', opacity: 1 },
    ],
    { duration: 180, easing: 'cubic-bezier(0, 0, 0.58, 1)' }
  )
  act(() => animations[0].onfinish?.())
  view.rerender(
    <HeightReveal open={false} keepMounted>
      {child}
    </HeightReveal>
  )
  expect(animate).toHaveBeenLastCalledWith(
    [
      { height: '440px', opacity: 1 },
      { height: '0px', opacity: 0 },
    ],
    { duration: 180, easing: 'cubic-bezier(0, 0, 0.58, 1)' }
  )
  expect(bounds).not.toHaveBeenCalled()
  expect(height).not.toHaveBeenCalled()
  expect(view.container.querySelector('[inert]')).toBeInTheDocument()
})
it('reverses continuously and retargets late data within remaining duration', () => {
  const view = render(
    <HeightReveal open={false} keepMounted>
      Content
    </HeightReveal>
  )
  reportHeight(400)
  view.rerender(
    <HeightReveal open keepMounted>
      Content
    </HeightReveal>
  )
  animations[0].currentTime = 90
  reportHeight(600)
  const [frames, timing] = animate.mock.calls[1]
  expect(Number.parseFloat(frames[0].height)).toBeGreaterThan(200)
  expect(Number.parseFloat(frames[0].height)).toBeLessThan(400)
  expect(timing.duration).toBe(90)
  expect(frames[1].height).toBe('600px')
  expect(animations[0].cancel).toHaveBeenCalledTimes(1)
  animations[1].currentTime = 45
  view.rerender(
    <HeightReveal open={false} keepMounted>
      Content
    </HeightReveal>
  )
  expect(Number.parseFloat(animate.mock.calls[2][0][0].height)).toBeGreaterThan(
    Number.parseFloat(frames[0].height)
  )
  expect(animate.mock.calls[2][0][1]).toEqual({ height: '0px', opacity: 0 })
})
it('unmounts only after exit and honors changes to reduced motion', () => {
  const view = render(<HeightReveal open>Content</HeightReveal>)
  reportHeight(200)
  view.rerender(<HeightReveal open={false}>Content</HeightReveal>)
  expect(screen.getByText('Content')).toBeInTheDocument()
  act(() => animations[0].onfinish?.())
  expect(screen.queryByText('Content')).not.toBeInTheDocument()
  view.rerender(
    <HeightReveal open keepMounted>
      Content
    </HeightReveal>
  )
  settings.reduced = true
  view.rerender(
    <HeightReveal open={false} keepMounted>
      Content
    </HeightReveal>
  )
  expect(view.container.querySelector('[data-height-reveal]')).toHaveStyle({ height: '0px' })
  expect(animations.at(-1)?.cancel).toHaveBeenCalled()
})
