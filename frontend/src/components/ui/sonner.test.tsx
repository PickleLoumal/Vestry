import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Button } from './Button'
import { Toaster } from './sonner'
import { toastIcons } from './toast-icons'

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
        <Button size="xs" variant="outline" className="ml-auto" onClick={undo}>
          Undo
        </Button>
      ),
      duration: Number.POSITIVE_INFINITY,
    })

    expect(await screen.findByText('购物 / 数码')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(undo).toHaveBeenCalledTimes(1)
    expect(view).not.toHaveBeenCalled()
  })

  it('keeps nested action labels out of the swipe gesture and invokes both actions', async () => {
    const view = vi.fn()
    const undo = vi.fn()
    render(<Toaster />)
    toast.success('Chat archived interaction', {
      action: <Button onClick={undo}>Undo archive</Button>,
      cancel: (
        <Button variant="secondary" onClick={view}>
          View archive
        </Button>
      ),
      duration: Number.POSITIVE_INFINITY,
    })
    for (const label of ['View archive', 'Undo archive']) {
      const button = await screen.findByRole('button', { name: label })
      const target = button.querySelector('span') ?? button
      const capture = vi.fn()
      target.setPointerCapture = capture
      fireEvent.pointerDown(target, { button: 0, pointerId: 1 })
      expect(capture).not.toHaveBeenCalled()
      fireEvent.pointerUp(target, { button: 0, pointerId: 1 })
      fireEvent.click(target)
    }
    expect(view).toHaveBeenCalledTimes(1)
    expect(undo).toHaveBeenCalledTimes(1)
  })

  it('uses Vestry artwork for every default status, explicit operations and close controls', async () => {
    render(<Toaster closeButton />)
    for (const type of ['success', 'info', 'warning', 'error', 'loading'] as const) {
      toast[type](`Icon status ${type}`, { duration: Number.POSITIVE_INFINITY })
    }
    toast.success('Icon archive operation', {
      icon: toastIcons.archive,
      duration: Number.POSITIVE_INFINITY,
    })
    for (const type of ['success', 'info', 'warning', 'error', 'loading']) {
      const title = await screen.findByText(`Icon status ${type}`)
      const item = title.closest('[data-sonner-toast]')
      expect(item?.querySelector('[data-icon] [data-vestry-icon]')).not.toBeNull()
      if (type === 'loading') {
        expect(item?.querySelector('[data-vestry-icon="ui_loading"]')).toHaveClass('animate-spin')
      }
    }
    const title = await screen.findByText('Icon archive operation')
    const item = title.closest<HTMLElement>('[data-sonner-toast]')
    if (!item) throw new Error('Archive toast is missing')
    expect(item.querySelector('[data-icon] [data-vestry-icon="archive_box"]')).not.toBeNull()
    expect(
      within(item).getByRole('button', { name: 'Close toast' }).querySelector('svg')
    ).toHaveAttribute('data-vestry-icon', 'ui_close')
  })
})
