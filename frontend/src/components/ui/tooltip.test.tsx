import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from './tooltip'

function Tip({ label = 'First', popup = false }: { label?: string; popup?: boolean }) {
  return (
    <Tooltip triggerPopupOpen={popup}>
      <TooltipTrigger asChild>
        <button type="button">{label}</button>
      </TooltipTrigger>
      <TooltipContent>{label} hint</TooltipContent>
    </Tooltip>
  )
}
const enter = (target: HTMLElement) => fireEvent.pointerEnter(target, { pointerType: 'mouse' })
const advance = (ms: number) => act(() => vi.advanceTimersByTime(ms))
beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('shared tooltip interactions', () => {
  it('waits 200ms and cancels when the pointer leaves early', () => {
    render(<Tip />)
    const button = screen.getByRole('button')
    enter(button)
    advance(199)
    expect(screen.queryByRole('tooltip')).toBeNull()
    fireEvent.pointerLeave(button)
    advance(1)
    expect(screen.queryByRole('tooltip')).toBeNull()
    enter(button)
    advance(200)
    expect(screen.getByRole('tooltip')).toHaveTextContent('First hint')
  })
  it('skips delay between neighbors for 300ms and shows only one tooltip', () => {
    render(
      <>
        <Tip />
        <Tip label="Second" />
      </>
    )
    const [first, second] = screen.getAllByRole('button')
    enter(first)
    advance(200)
    fireEvent.pointerLeave(first)
    advance(299)
    enter(second)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Second hint')
    enter(first)
    expect(screen.getAllByRole('tooltip')).toHaveLength(1)
    expect(screen.getByRole('tooltip')).toHaveTextContent('First hint')
    fireEvent.pointerLeave(first)
    advance(301)
    enter(second)
    expect(screen.queryByRole('tooltip')).toBeNull()
    advance(200)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Second hint')
  })
  it('honors provider delay rather than ignoring it', () => {
    render(
      <TooltipProvider delayDuration={500}>
        <Tip />
      </TooltipProvider>
    )
    enter(screen.getByRole('button'))
    advance(499)
    expect(screen.queryByRole('tooltip')).toBeNull()
    advance(1)
    expect(screen.getByRole('tooltip')).toBeVisible()
  })
  it('dismisses on click and stays closed during pointer movement until re-entry', () => {
    render(<Tip />)
    const button = screen.getByRole('button')
    enter(button)
    advance(200)
    fireEvent.pointerDown(button)
    fireEvent.click(button)
    fireEvent.pointerMove(button, { pointerType: 'mouse' })
    advance(500)
    expect(screen.queryByRole('tooltip')).toBeNull()
    fireEvent.pointerLeave(button)
    enter(button)
    advance(200)
    expect(screen.getByRole('tooltip')).toBeVisible()
  })
  it('does not reopen from focus restoration when a popup closes', () => {
    const view = render(<Tip />)
    const button = screen.getByRole('button')
    vi.spyOn(button, 'matches').mockImplementation((selector) => selector === ':focus-visible')
    enter(button)
    advance(200)
    view.rerender(<Tip popup />)
    fireEvent.pointerLeave(button)
    view.rerender(<Tip />)
    fireEvent.focus(button)
    advance(500)
    expect(screen.queryByRole('tooltip')).toBeNull()
    enter(button)
    advance(200)
    expect(screen.getByRole('tooltip')).toBeVisible()
  })
  it('opens only for focus-visible and dismisses on blur', () => {
    render(<Tip />)
    const button = screen.getByRole('button')
    const matches = vi.spyOn(button, 'matches').mockReturnValue(false)
    fireEvent.focus(button)
    expect(screen.queryByRole('tooltip')).toBeNull()
    matches.mockImplementation((selector) => selector === ':focus-visible')
    fireEvent.focus(button)
    expect(screen.getByRole('tooltip')).toBeVisible()
    fireEvent.blur(button)
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
  it('ignores touch hover and cancels pending timers on Escape and window blur', () => {
    render(<Tip />)
    const button = screen.getByRole('button')
    fireEvent.pointerEnter(button, { pointerType: 'touch' })
    advance(200)
    expect(screen.queryByRole('tooltip')).toBeNull()
    enter(button)
    fireEvent.keyDown(window, { key: 'Escape' })
    advance(200)
    expect(screen.queryByRole('tooltip')).toBeNull()
    enter(button)
    advance(200)
    fireEvent.blur(window)
    expect(screen.queryByRole('tooltip')).toBeNull()
    enter(button)
    advance(200)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
  it('preserves child events and existing accessible descriptions', () => {
    const onClick = vi.fn()
    render(
      <Tooltip>
        <TooltipTrigger asChild>
          <button type="button" aria-describedby="help" onClick={onClick}>
            Action
          </button>
        </TooltipTrigger>
        <TooltipContent>Hint</TooltipContent>
      </Tooltip>
    )
    const button = screen.getByRole('button')
    enter(button)
    advance(200)
    expect(button.getAttribute('aria-describedby')).toContain('help ')
    fireEvent.click(button)
    expect(onClick).toHaveBeenCalledOnce()
    expect(button).toHaveAttribute('aria-describedby', 'help')
  })
})

it('allows keyboard focus to move between tooltip triggers', () => {
  render(
    <>
      <Tip />
      <Tip label="Second" />
    </>
  )
  const [first, second] = screen.getAllByRole('button')
  for (const button of [first, second]) {
    vi.spyOn(button, 'matches').mockImplementation((selector) => selector === ':focus-visible')
  }
  fireEvent.focus(first)
  expect(screen.getByRole('tooltip')).toHaveTextContent('First hint')
  fireEvent.blur(first)
  fireEvent.focus(second)
  expect(screen.getByRole('tooltip')).toHaveTextContent('Second hint')
})

it('cancels a pending hover on unmount and resets the shared delay window', () => {
  const first = render(<Tip />)
  enter(screen.getByRole('button'))
  first.unmount()
  advance(300)
  expect(screen.queryByRole('tooltip')).toBeNull()
  const second = render(<Tip />)
  enter(screen.getByRole('button'))
  advance(200)
  fireEvent.pointerLeave(screen.getByRole('button'))
  second.unmount()
  render(<Tip />)
  enter(screen.getByRole('button'))
  expect(screen.queryByRole('tooltip')).toBeNull()
  advance(200)
  expect(screen.getByRole('tooltip')).toBeVisible()
})
