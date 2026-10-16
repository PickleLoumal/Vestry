import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { TurnSubmitButton } from '../TurnSubmitButton'

describe('TurnSubmitButton lifecycle', () => {
  it('switches send, stop and steer actions in place without losing focus', () => {
    const props = {
      isProcessing: false,
      canSend: true,
      hasDraft: true,
      interruptPending: false,
      queueingPreference: 'queue' as const,
      onSend: vi.fn(),
      onStop: vi.fn(),
    }
    const { rerender } = render(<TurnSubmitButton {...props} />)
    const button = screen.getByRole('button', { name: 'Send message' })
    button.focus()
    fireEvent.click(button)
    expect(props.onSend).toHaveBeenCalledTimes(1)

    rerender(<TurnSubmitButton {...props} isProcessing hasDraft={false} canSend={false} />)
    expect(screen.getByRole('button', { name: 'Stop generation' })).toBe(button)
    expect(button).toHaveFocus()
    fireEvent.click(button)
    expect(props.onStop).toHaveBeenCalledTimes(1)

    rerender(<TurnSubmitButton {...props} isProcessing queueingPreference="steer" />)
    expect(screen.getByRole('button', { name: 'Steer active turn' })).toBe(button)
    fireEvent.click(button)
    expect(props.onSend).toHaveBeenCalledTimes(2)
    expect(props.onStop).toHaveBeenCalledTimes(1)
  })

  it('blocks duplicate interrupts and restores sending when the turn ends', () => {
    const props = {
      isProcessing: true,
      canSend: false,
      hasDraft: false,
      interruptPending: true,
      queueingPreference: 'queue' as const,
      onSend: vi.fn(),
      onStop: vi.fn(),
    }
    const { rerender } = render(<TurnSubmitButton {...props} />)
    const button = screen.getByRole('button', { name: 'Stop generation' })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'true')
    fireEvent.click(button)
    expect(props.onStop).not.toHaveBeenCalled()

    rerender(<TurnSubmitButton {...props} isProcessing={false} canSend />)
    expect(screen.getByRole('button', { name: 'Send message' })).toBeEnabled()
    expect(button).not.toHaveAttribute('aria-busy')
    fireEvent.click(button)
    expect(props.onSend).toHaveBeenCalledTimes(1)
  })
})
