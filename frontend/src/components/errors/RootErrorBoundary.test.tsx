import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RootErrorBoundary, RootFatalErrorScreen } from './RootErrorBoundary'

function BrokenView(): ReactNode {
  throw new Error('render failed')
}

describe('RootErrorBoundary', () => {
  const originalExecCommand = Object.getOwnPropertyDescriptor(document, 'execCommand')

  beforeEach(() => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn((query: string) => ({
        matches: false,
        media: query,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }))
    )
  })

  afterEach(() => {
    toast.dismiss()
    vi.unstubAllGlobals()
    if (originalExecCommand) {
      Object.defineProperty(document, 'execCommand', originalExecCommand)
    } else {
      Reflect.deleteProperty(document, 'execCommand')
    }
  })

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
    expect(await screen.findByText('Copied')).toBeVisible()
    expect(document.querySelector('[data-sonner-toast] [data-description]')).toBeNull()
    expect(screen.getByText('Copied').closest('[data-sonner-toast]')).toBeInTheDocument()
  })

  it('automatically copies complete diagnostics when Clipboard API permission is blocked', async () => {
    const user = userEvent.setup()
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(
      new DOMException('Denied', 'NotAllowedError')
    )
    let copiedText = ''
    const execCommand = vi.fn(() => {
      copiedText = (document.activeElement as HTMLTextAreaElement).value
      return true
    })
    Object.defineProperty(document, 'execCommand', { configurable: true, value: execCommand })
    render(
      <RootFatalErrorScreen
        error={new ReferenceError('confirmManualAccountAndAddAnother is not defined')}
        componentStack={'\n at CsvOnboardingFlow (CsvOnboardingFlow.tsx:354:3)'}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Copy details' }))

    expect(execCommand).toHaveBeenCalledWith('copy')
    expect(copiedText).toContain('confirmManualAccountAndAddAnother is not defined')
    expect(copiedText).toContain('Component stack:\nat CsvOnboardingFlow')
    expect(copiedText).toContain(`Page: ${window.location.pathname}`)
    expect(document.querySelector('textarea')).toBeNull()
    expect(await screen.findByText('Copied')).toBeVisible()
    expect(document.querySelector('[data-sonner-toast] [data-description]')).toBeNull()
    expect(screen.queryByText(/Select the text/)).not.toBeInTheDocument()
  })

  it('copies the component stack and keeps reload available when copying fails', async () => {
    const user = userEvent.setup()
    const writeText = vi
      .spyOn(navigator.clipboard, 'writeText')
      .mockRejectedValue(new Error('Denied'))
    Object.defineProperty(document, 'execCommand', {
      configurable: true,
      value: vi.fn().mockReturnValue(false),
    })
    const reload = vi.fn()
    render(
      <RootFatalErrorScreen
        error={new Error('Invalid proposal')}
        componentStack={'\n at CategoryProposal (category.tsx:42:5)'}
        onReload={reload}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Copy details' }))
    await waitFor(() =>
      expect(screen.getByText('Could not copy details. Try again.')).toBeVisible()
    )
    expect(screen.queryByText(/Select the text/)).not.toBeInTheDocument()
    expect(screen.queryByText('Copied')).not.toBeInTheDocument()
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
