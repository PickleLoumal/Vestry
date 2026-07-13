import { render, waitFor } from '@testing-library/react'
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
    vi.unstubAllGlobals()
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
