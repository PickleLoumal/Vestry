import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingDebugResetButton } from './OnboardingDebugResetButton'

const mocks = vi.hoisted(() => ({
  id: 'c119c043-2f16-45a2-886c-4d8d6cf48f6d',
  local: true,
  post: vi.fn(),
  error: vi.fn(),
}))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: mocks.id } }) }))
vi.mock('@/shared/api/runtime', () => ({ isLocalAppMode: () => mocks.local }))
vi.mock('@/lib/userClient', () => ({ userClient: { post: mocks.post } }))
vi.mock('sonner', () => ({ toast: { error: mocks.error } }))

beforeEach(() => {
  mocks.id = 'c119c043-2f16-45a2-886c-4d8d6cf48f6d'
  mocks.local = true
  mocks.post.mockReset()
  mocks.error.mockReset()
})

describe('temporary onboarding reset', () => {
  it('hides the action from other accounts and server mode', () => {
    mocks.id = 'other-user'
    const { rerender } = render(<OnboardingDebugResetButton />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    mocks.id = 'c119c043-2f16-45a2-886c-4d8d6cf48f6d'
    mocks.local = false
    rerender(<OnboardingDebugResetButton />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('submits once and disables the button while reset is pending', () => {
    mocks.post.mockReturnValue(new Promise(() => {}))
    render(<OnboardingDebugResetButton />)
    const button = screen.getByRole('button', { name: /Reset onboarding/ })
    fireEvent.click(button)
    fireEvent.click(button)
    expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/onboarding/debug/reset')
    expect(button).toBeDisabled()
  })

  it('shows a reset failure and allows a retry', async () => {
    mocks.post.mockRejectedValue(new Error('Stop active test-account chats before resetting.'))
    render(<OnboardingDebugResetButton />)
    fireEvent.click(screen.getByRole('button', { name: /Reset onboarding/ }))
    await waitFor(() => expect(mocks.error).toHaveBeenCalledOnce())
    expect(screen.getByRole('button', { name: /Reset onboarding/ })).toBeEnabled()
  })
})
