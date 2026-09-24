import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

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

  it('keeps native newest-first ordering and expands the queue on hover', async () => {
    render(<Toaster />)
    toast.error('First save failed', { id: 'first-save', duration: Number.POSITIVE_INFINITY })
    toast.error('Second save failed', { id: 'second-save', duration: Number.POSITIVE_INFINITY })
    await waitFor(() => {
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
})
