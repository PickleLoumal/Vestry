import '@testing-library/jest-dom/vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from 'sonner'
import { describe, expect, it, vi } from 'vitest'

import { OnboardingAccountMenu } from './OnboardingAccountMenu'

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }))

describe('OnboardingAccountMenu', () => {
  it('opens from the email with the keyboard and logs out only after selection', async () => {
    const user = userEvent.setup()
    const onLogout = vi.fn().mockResolvedValue(undefined)
    render(<OnboardingAccountMenu email="ada@example.com" onLogout={onLogout} />)

    await user.tab()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('button', { name: 'Log out' })).toBeVisible()
    expect(onLogout).not.toHaveBeenCalled()
    await user.keyboard('{Enter}')

    await waitFor(() => expect(onLogout).toHaveBeenCalledOnce())
    expect(screen.queryByRole('button', { name: 'Log out' })).not.toBeInTheDocument()
  })

  it('disables reopening the menu while logout is pending', async () => {
    const user = userEvent.setup()
    let finishLogout!: () => void
    const onLogout = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finishLogout = resolve
        })
    )
    render(<OnboardingAccountMenu email="ada@example.com" onLogout={onLogout} />)

    const email = screen.getByRole('button', { name: 'ada@example.com' })
    await user.click(email)
    fireEvent.click(screen.getByRole('button', { name: 'Log out' }))
    expect(email).toBeDisabled()
    await user.click(email)
    expect(onLogout).toHaveBeenCalledOnce()
    expect(screen.queryByRole('button', { name: 'Log out' })).not.toBeInTheDocument()

    finishLogout()
    await waitFor(() => expect(email).toBeEnabled())
  })

  it('reports a failed logout and allows retry without changing the email', async () => {
    const user = userEvent.setup()
    const onLogout = vi
      .fn()
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValue(undefined)
    render(<OnboardingAccountMenu email="ada@example.com" onLogout={onLogout} />)

    const email = screen.getByRole('button', { name: 'ada@example.com' })
    await user.click(email)
    await user.click(screen.getByRole('button', { name: 'Log out' }))
    expect(toast.error).toHaveBeenCalledWith('We could not log you out. Try again.')
    expect(email).toBeEnabled()
    await user.click(email)
    await user.click(screen.getByRole('button', { name: 'Log out' }))
    await waitFor(() => expect(onLogout).toHaveBeenCalledTimes(2))
  })
})
