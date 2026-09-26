import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { OnboardingCompletionInsights } from './OnboardingCompletionInsights'

describe('OnboardingCompletionInsights', () => {
  it('shows the scope and original reference for each result before entering the app', async () => {
    const user = userEvent.setup()
    const onEnter = vi.fn()
    render(<OnboardingCompletionInsights onEnter={onEnter} />)

    expect(
      screen.getByRole('heading', {
        name: 'Master your personal finances to build lasting wealth.',
      })
    ).toBeVisible()
    expect(screen.getByRole('button', { name: 'Back' })).toBeDisabled()
    expect(screen.getByText(/one-standard-deviation/)).toBeVisible()
    expect(
      screen.getByRole('link', { name: /Wealth Accumulation and the Propensity to Plan/ })
    ).toHaveAttribute('href', 'https://doi.org/10.1162/00335530360698487')
    expect(screen.queryByRole('button', { name: 'Enter Vestry' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Put your assets in balance.' })).toBeVisible()
    )
    expect(screen.getByText(/most affected 20%/)).toBeVisible()
    expect(screen.getByRole('link')).toHaveAttribute('href', 'https://doi.org/10.1111/jofi.12231')

    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Keep more for your future.' })).toBeVisible()
    )
    expect(screen.getByText(/SEC illustration/)).toBeVisible()
    expect(screen.getByRole('link')).toHaveAttribute(
      'href',
      'https://www.investor.gov/introduction-investing/getting-started/understanding-fees'
    )
    expect(screen.getByRole('link')).toHaveAttribute('rel', 'noopener noreferrer')
    expect(onEnter).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Enter Vestry' }))
    expect(onEnter).toHaveBeenCalledOnce()
  })

  it('lets readers revisit earlier evidence without entering or restarting setup', async () => {
    const user = userEvent.setup()
    const onEnter = vi.fn()
    render(<OnboardingCompletionInsights onEnter={onEnter} />)
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await screen.findByRole('heading', { name: 'Put your assets in balance.' })
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() =>
      expect(
        screen.getByRole('heading', {
          name: 'Master your personal finances to build lasting wealth.',
        })
      ).toBeVisible()
    )
    expect(screen.getByRole('button', { name: 'Back' })).toBeDisabled()
    expect(screen.getByRole('navigation', { name: 'Research insights' })).toContainElement(
      screen.getByRole('link', { name: /Ameriks, Caplin & Leahy/ })
    )
    expect(onEnter).not.toHaveBeenCalled()
  })
})
