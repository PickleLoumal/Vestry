import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ContextWindowIndicator } from '../ContextWindowIndicator'

const usage = {
  activeContextTokens: 125_000,
  modelContextWindow: 950_000,
  providerModel: 'deepseek-v4-flash',
  source: 'provider' as const,
}

afterEach(() => vi.useRealTimers())

describe('ContextWindowIndicator', () => {
  it('delays hover and keeps the open tooltip mounted when usage updates', () => {
    vi.useFakeTimers()
    const { rerender } = render(<ContextWindowIndicator usage={usage} />)
    const trigger = screen.getByRole('button')
    fireEvent.pointerMove(trigger, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(100))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    fireEvent.pointerLeave(trigger, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(200))
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    fireEvent.pointerMove(trigger, { pointerType: 'mouse' })
    act(() => vi.advanceTimersByTime(200))
    const tooltip = screen.getByRole('tooltip')
    expect(tooltip).toHaveTextContent('125k / 950k tokens used')
    rerender(<ContextWindowIndicator usage={{ ...usage, activeContextTokens: 126_000 }} />)
    expect(screen.getByRole('tooltip')).toBe(tooltip)
    expect(tooltip).toHaveTextContent('126k / 950k tokens used')
  })

  it('opens on keyboard focus and dismisses on Escape', () => {
    render(<ContextWindowIndicator usage={usage} />)
    const trigger = screen.getByRole('button')
    vi.spyOn(trigger, 'matches').mockImplementation(selector => selector === ':focus-visible')
    fireEvent.focus(trigger)
    expect(screen.getByRole('tooltip')).toHaveTextContent('13% full')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })
})
