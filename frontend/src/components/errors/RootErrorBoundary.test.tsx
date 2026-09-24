import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { RootErrorBoundary, RootFatalErrorScreen } from './RootErrorBoundary'

function BrokenView(): ReactNode {
  throw new Error('render failed')
}

describe('RootErrorBoundary', () => {
  it('replaces a failed application tree with a recoverable fatal-error screen', () => {
    const onError = vi.fn()
    vi.spyOn(console, 'error').mockImplementation(() => undefined)

    render(
      <RootErrorBoundary onError={onError}>
        <BrokenView />
      </RootErrorBoundary>
    )

    expect(screen.getByTestId('root-fatal-error')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Something interrupted this view.' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Reload Vestry' })).toBeEnabled()
    expect(screen.getByRole('alert')).toHaveTextContent('Error: render failed')
    expect(screen.getByText('Component').nextElementSibling).toHaveTextContent('BrokenView')
    expect(screen.queryByText(/Your data is safe/)).not.toBeInTheDocument()
    expect(onError).toHaveBeenCalledOnce()
    expect(onError.mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({ message: 'render failed' })
    )
  })

  it('reloads the application from the fatal-error screen', () => {
    const onReload = vi.fn()

    render(<RootFatalErrorScreen onReload={onReload} />)
    fireEvent.click(screen.getByRole('button', { name: 'Reload Vestry' }))

    expect(onReload).toHaveBeenCalledOnce()
  })

  it('keeps recovery clickable when a failed modal leaves body pointer events disabled', async () => {
    const previousPointerEvents = document.body.style.pointerEvents
    document.body.style.pointerEvents = 'none'
    try {
      const onReload = vi.fn()
      render(<RootFatalErrorScreen onReload={onReload} />)

      await userEvent.setup().click(screen.getByRole('button', { name: 'Reload Vestry' }))

      expect(onReload).toHaveBeenCalledOnce()
      expect(document.body.style.pointerEvents).toBe('none')
    } finally {
      document.body.style.pointerEvents = previousPointerEvents
    }
  })

  it('renders children while the application tree is healthy', () => {
    render(
      <RootErrorBoundary>
        <p>Healthy application</p>
      </RootErrorBoundary>
    )

    expect(screen.getByText('Healthy application')).toBeVisible()
    expect(screen.queryByTestId('root-fatal-error')).not.toBeInTheDocument()
  })

  it('copies the actual startup failure and cause with its source location', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    const cause = new Error('Module download failed')
    const error = new TypeError('Could not load application', { cause })
    error.stack = 'TypeError: Could not load application\n    at loadApp (main.tsx:32:10)'
    render(<RootFatalErrorScreen error={error} stage="startup" />)

    expect(screen.getByRole('alert')).toHaveTextContent('TypeError: Could not load application')
    expect(screen.getByText(/Application startup failed/)).toBeVisible()
    expect(screen.getByText('Reported location').nextElementSibling).toHaveTextContent(
      'main.tsx:32:10'
    )
    await user.click(screen.getByRole('button', { name: 'Copy details' }))
    expect(writeText).toHaveBeenCalledWith(
      expect.stringContaining('Caused by:\nError: Module download failed')
    )
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining('main.tsx:32:10'))
    expect(screen.getByRole('status')).toHaveTextContent('Copied')
  })

  it('copies the component stack and keeps reload available when copying fails', async () => {
    const user = userEvent.setup()
    const writeText = vi
      .spyOn(navigator.clipboard, 'writeText')
      .mockRejectedValue(new Error('Denied'))
    const reload = vi.fn()
    render(
      <RootFatalErrorScreen
        error={new Error('Invalid proposal')}
        componentStack={'\n at CategoryProposal (category.tsx:42:5)'}
        onReload={reload}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Copy details' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Could not copy'))
    expect(writeText).toHaveBeenCalledWith(
      expect.stringContaining('Component stack:\nat CategoryProposal (category.tsx:42:5)')
    )
    await user.click(screen.getByRole('button', { name: 'Reload Vestry' }))
    expect(reload).toHaveBeenCalledOnce()
  })

  it('handles non-Error throws and circular error causes without crashing the recovery screen', () => {
    function ThrowNull(): ReactNode {
      throw null
    }
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const { unmount } = render(
      <RootErrorBoundary>
        <ThrowNull />
      </RootErrorBoundary>
    )
    expect(screen.getByRole('alert')).toHaveTextContent('No error details were provided.')
    unmount()

    const error = new Error('Circular cause')
    error.cause = error
    render(<RootFatalErrorScreen error={error} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Error: Circular cause')
    expect(screen.getByRole('button', { name: 'Reload Vestry' })).toBeEnabled()
  })
})
