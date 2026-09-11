import { fireEvent, render, screen } from '@testing-library/react'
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
})
