import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  ONBOARDING_COMPLETION_GREETINGS,
  OnboardingCompletionWelcome,
} from './OnboardingCompletionWelcome'

describe('OnboardingCompletionWelcome', () => {
  it('presents the multilingual handwritten greeting and enters only after the explicit click', () => {
    const onEnter = vi.fn()
    render(<OnboardingCompletionWelcome onEnter={onEnter} />)

    expect(ONBOARDING_COMPLETION_GREETINGS.map(({ text }) => text)).toEqual(
      expect.arrayContaining(['Hello', 'Hola'])
    )
    expect(screen.getByRole('heading', { name: 'Hello' })).toBeInTheDocument()
    expect(onEnter).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Enter Vestry' }))
    expect(onEnter).toHaveBeenCalledOnce()
  })
})
