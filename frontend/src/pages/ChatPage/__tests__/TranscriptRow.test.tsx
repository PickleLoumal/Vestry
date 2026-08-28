import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { SteeringUserMessageBubble, TranscriptRow } from '../TranscriptRow'

describe('SteeringUserMessageBubble', () => {
  it('uses the recovered user-message hierarchy and shared geometry', () => {
    const { container } = render(
      <SteeringUserMessageBubble
        item={{
          kind: 'steering_user_message',
          itemId: 'steer-1',
          targetTurnId: 'turn-1',
          clientUserMessageId: 'steer-client-1',
          content: 'Change direction',
          status: 'accepted',
        }}
      />
    )

    const owner = container.querySelector('[data-steering-user-message]')
    const bubble = screen.getByText('Change direction').closest('[data-user-message-bubble]')

    expect(owner).toHaveClass(
      'group',
      'flex',
      'w-full',
      'flex-col',
      'items-end',
      'justify-end',
      'gap-1'
    )
    expect(owner).toHaveAttribute('data-steering-status', 'accepted')
    expect(bubble).toHaveClass(
      'vestry-user-message-bubble',
      'max-w-[77%]',
      'rounded-2xl',
      'px-3',
      'py-2'
    )
    expect(bubble).toHaveAttribute('tabindex', '0')
  })

  it('shares the same bubble primitive with ordinary user messages', () => {
    render(
      <TranscriptRow
        msg={{
          id: 1,
          role: 'user',
          content: 'Original question',
          timestamp: '',
        }}
      />
    )

    const bubble = screen.getByText('Original question').closest('[data-user-message-bubble]')
    expect(bubble).toHaveClass(
      'vestry-user-message-bubble',
      'max-w-[77%]',
      'rounded-2xl',
      'px-3',
      'py-2'
    )
  })
})
