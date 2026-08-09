import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { GettingStartedChecklistDemo } from './GettingStartedChecklistDemo'

describe('GettingStartedChecklistDemo', () => {
  it('keeps the tutorial optional while completing the checklist from the real action', () => {
    render(<GettingStartedChecklistDemo />)

    expect(screen.getByText('2 of 5 tasks completed')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Create your monthly budget/ }))
    expect(screen.getByTestId('guide-invite')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Show me' }))
    expect(screen.getByTestId('spotlight-message')).toBeInTheDocument()

    fireEvent.click(screen.getByTestId('set-monthly-budget'))
    expect(screen.getByTestId('guide-success')).toBeInTheDocument()
    expect(screen.getByText('HKD 31,800')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Continue to goals' }))
    expect(screen.getByText('3 of 5 tasks completed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Create your monthly budget/ })).toBeDisabled()
  })

  it('dismisses the guide without completing the checklist task', () => {
    render(<GettingStartedChecklistDemo />)

    fireEvent.click(screen.getByRole('button', { name: /Create your monthly budget/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Skip guide' }))

    expect(screen.queryByTestId('guide-invite')).not.toBeInTheDocument()
    expect(
      screen.getByLabelText('Open getting started checklist, 2 of 5 complete')
    ).toBeInTheDocument()
  })
})
