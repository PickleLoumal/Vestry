import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ImagePreviewDialog } from '../ImagePreviewDialog'

function Harness({ gallery = false }: { gallery?: boolean }) {
  const [open, setOpen] = useState(false)
  const [index, setIndex] = useState(0)
  return (
    <ImagePreviewDialog
      src={index === 0 ? '/receipt.png' : '/second.png'}
      alt={index === 0 ? 'Receipt' : 'Second image'}
      filename="receipt.png"
      open={open}
      onOpenChange={setOpen}
      onPreviousImage={gallery && index > 0 ? () => setIndex(index - 1) : undefined}
      onNextImage={gallery && index === 0 ? () => setIndex(index + 1) : undefined}
      disableOpenAnimation={gallery}
      triggerContent={<button type="button">Preview receipt</button>}
    />
  )
}

describe('Vestry image preview', () => {
  it('restores controls and returns focus after Escape', async () => {
    render(<Harness />)
    const trigger = screen.getByRole('button', { name: 'Preview receipt' })
    trigger.focus()
    fireEvent.click(trigger)
    const dialog = await screen.findByRole('dialog', { name: 'Image preview' })
    expect(screen.getByRole('button', { name: 'Zoom out image' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Zoom in image' })).toBeInTheDocument()
    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.getAttribute('href')).toBe('/receipt.png')
      expect(this.download).toBe('receipt.png')
    })
    fireEvent.click(screen.getByRole('button', { name: 'Download image' }))
    expect(download).toHaveBeenCalledOnce()
    fireEvent.keyDown(dialog, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(trigger).toHaveFocus()
    vi.restoreAllMocks()
  })

  it('uses fit-aware zoom steps and closes on blank-area click when zoomed', async () => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 800, 600))
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: 'Preview receipt' }))
    const image = screen.getByRole('img', { name: 'Receipt' })
    Object.defineProperties(image, {
      naturalWidth: { configurable: true, value: 1600 },
      naturalHeight: { configurable: true, value: 1200 },
    })
    fireEvent.load(image)
    expect(screen.getByText('50%')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in image' }))
    expect(screen.getByText('67%')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Zoom out image' }))
    expect(screen.getByText('50%')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in image' }))
    fireEvent.pointerDown(screen.getByTestId('image-preview-dismiss-area'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    vi.restoreAllMocks()
  })

  it('navigates images with the original arrow controls and keys', () => {
    render(<Harness gallery />)
    fireEvent.click(screen.getByRole('button', { name: 'Preview receipt' }))
    fireEvent.click(screen.getByRole('button', { name: 'Next image' }))
    expect(screen.getByRole('img', { name: 'Second image' })).toHaveAttribute('src', '/second.png')
    expect(screen.queryByRole('button', { name: 'Next image' })).not.toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'ArrowLeft' })
    expect(screen.getByRole('img', { name: 'Receipt' })).toHaveAttribute('src', '/receipt.png')
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'ArrowRight' })
    expect(screen.getByRole('img', { name: 'Second image' })).toBeInTheDocument()
  })
})
