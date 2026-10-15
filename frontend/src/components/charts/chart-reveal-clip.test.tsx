import { render, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ChartRevealClip } from './chart-reveal-clip'

it('replays Motion on the same SVG node, completes once and does not replay on resize', async () => {
  const complete = vi.fn()
  const props = { clipPathId: 'clip', height: 200, targetWidth: 600, revealEpoch: 1,
    enterTransition: { type: 'tween' as const, duration: 0 }, onComplete: complete }
  const view = render(<svg><ChartRevealClip {...props} /></svg>)
  const rect = view.container.querySelector('rect')
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1))
  view.rerender(<svg><ChartRevealClip {...props} targetWidth={800} /></svg>)
  expect(view.container.querySelector('rect')).toBe(rect)
  expect(complete).toHaveBeenCalledTimes(1)
  view.rerender(<svg><ChartRevealClip {...props} targetWidth={800} revealEpoch={2} /></svg>)
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(2))
  expect(view.container.querySelector('rect')).toBe(rect)
  view.rerender(<svg><ChartRevealClip {...props} animating={false} revealEpoch={2} /></svg>)
  expect(view.container.querySelector('rect')).toBe(rect)
})

it('closes the existing clip before a new reveal can paint', async () => {
  const complete = vi.fn()
  const props = { clipPathId: 'reset-clip', height: 200, targetWidth: 600, revealEpoch: 1,
    enterTransition: { type: 'tween' as const, duration: 0 }, onComplete: complete }
  const view = render(<svg><ChartRevealClip {...props} /></svg>)
  await waitFor(() => expect(complete).toHaveBeenCalledTimes(1))
  view.rerender(<svg><ChartRevealClip {...props} animating={false} /></svg>)
  const rect = view.container.querySelector('rect')
  await waitFor(() => expect(parseFloat(rect?.getAttribute('width') ?? '')).toBe(600))
  view.rerender(<svg><ChartRevealClip {...props} revealEpoch={2} enterTransition={{ type: 'tween', duration: 1 }} /></svg>)
  expect(view.container.querySelector('rect')).toBe(rect)
  expect(parseFloat(rect?.getAttribute('width') ?? '')).toBe(0)
})
