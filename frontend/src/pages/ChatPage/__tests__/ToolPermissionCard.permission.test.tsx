import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ToolPermissionCard } from '../ToolPermissionCard'
import type { ToolPermissionState } from '../types'

describe('ToolPermissionCard.permission', () => {
  it('renders authorization requests and forwards decisions', () => {
    const onDecision = vi.fn()
    const permission: ToolPermissionState = {
      callId: 'call_1',
      toolName: 'propose_transaction',
      arguments: { amount: 450, currency: 'CNY', description: 'Visa fee' },
      decision: 'ask',
      status: 'pending',
      reason: 'Needs approval',
      matchedRule: 'manual_review',
    }

    render(<ToolPermissionCard permission={permission} onDecision={onDecision} />)

    expect(screen.getByText('Authorization request')).toBeInTheDocument()
    expect(screen.getByText('Pending approval')).toBeInTheDocument()
    expect(screen.getByText('Needs approval')).toBeInTheDocument()
    expect(screen.getByText(/Policy match/)).toHaveTextContent('manual_review')

    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))
    expect(onDecision).toHaveBeenCalledWith('call_1', true)
  })
})
