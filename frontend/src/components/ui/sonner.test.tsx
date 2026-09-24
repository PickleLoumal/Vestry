import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Button } from './Button'
import { Toaster } from './sonner'

describe('Toaster', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }))
    )
  })

  afterEach(() => {
    toast.dismiss()
    cleanup()
    vi.unstubAllGlobals()
  })

  it('keeps newest-first ordering and expands the top-center queue on hover', async () => {
    render(<Toaster />)
    toast.error('First save failed', { id: 'first-save', duration: Number.POSITIVE_INFINITY })
    toast.error('Second save failed', { id: 'second-save', duration: Number.POSITIVE_INFINITY })
    await waitFor(() => {
      const toaster = document.querySelector('[data-sonner-toaster]')
      expect(toaster).toHaveAttribute('data-y-position', 'top')
      expect(toaster).toHaveAttribute('data-x-position', 'center')
      const first = screen.getByText('First save failed').closest('[data-sonner-toast]')
      const second = screen.getByText('Second save failed').closest('[data-sonner-toast]')
      expect(second).toHaveAttribute('data-index', '0')
      expect(second).toHaveAttribute('data-front', 'true')
      expect(first).toHaveAttribute('data-index', '1')
      expect(first).toHaveAttribute('data-expanded', 'false')
    })
    fireEvent.mouseMove(screen.getByText('Second save failed'))
    await waitFor(() => {
      for (const notification of document.querySelectorAll('[data-sonner-toast]'))
        expect(notification).toHaveAttribute('data-expanded', 'true')
    })
  })

  it('uses the app surface radius while preserving caller styles', async () => {
    render(<Toaster style={{ opacity: 0.9 }} />)
    toast('Radius preview')

    await waitFor(() => {
      expect(document.querySelector('[data-sonner-toaster]')).toHaveStyle({
        '--border-radius': '16px',
        opacity: '0.9',
      })
    })
  })

  it('renders View and Undo as separate actions on a notification', async () => {
    const view = vi.fn()
    const undo = vi.fn()
    render(<Toaster />)
    toast.success('Category added', {
      description: '购物 / 数码',
      action: (
        <Button size="xs" onClick={view}>
          View
        </Button>
      ),
      cancel: (
        <Button size="xs" variant="outline" className="ml-auto rounded-full" onClick={undo}>
          Undo
        </Button>
      ),
      duration: Number.POSITIVE_INFINITY,
    })

    expect(await screen.findByText('购物 / 数码')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'View' })).toHaveClass(
      'vestry-action-button',
      'rounded-full'
    )
    expect(screen.getByRole('button', { name: 'Undo' })).toHaveClass('ml-auto', 'border-border')
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(undo).toHaveBeenCalledTimes(1)
    expect(view).not.toHaveBeenCalled()
  })
})
