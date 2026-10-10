import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import type { AccountResponse } from '@/shared/api'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountCardArtPicker, AccountCardDesignControl } from './AccountCardArtPicker'
import { AccountCardFace } from './AccountCardFace'
import { AccountCardPresetPicker } from './AccountCardPresetPicker'
import { AccountCardThumbnail } from './AccountCardThumbnail'
import { readAccountCardArt, setAccountCardArt } from './accountCardArt'
import {
  CARD_ARTWORK,
  DEFAULT_CARD_ARTWORK,
  PAYMENT_CARD_ARTWORK,
  VESTRY_CARD_ARTWORK,
  cardArtworkUrl,
  filterCardArtwork,
  findCardArtwork,
} from './card-art/catalogue'
import { uploadCardArtwork } from './card-art/uploads'

const account: AccountResponse = {
  id: 'art-test-account',
  name: 'My card',
  type: 'credit_card',
  currency_code: 'HKD',
  current_balance: -100,
  include_net_worth: true,
  card_network: 'visa',
  card_last4: '1234',
}
const first = CARD_ARTWORK.find((art) => art.id.startsWith('cardentify:'))!
const uploadedImage = 'data:image/webp;base64,UklGRg=='

function mockImageDecoding(automatic = true) {
  const images: {
    onload: (() => void) | null
    onerror: (() => void) | null
  }[] = []
  vi.stubGlobal(
    'Image',
    class {
      naturalWidth = 3200
      naturalHeight = 2000
      onload: (() => void) | null = null
      onerror: (() => void) | null = null
      set src(_value: string) {
        images.push(this)
        if (automatic) queueMicrotask(() => this.onload?.())
      }
    }
  )
  const drawImage = vi.fn()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    drawImage,
  } as unknown as CanvasRenderingContext2D)
  vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue(uploadedImage)
  return { images, drawImage }
}

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('Packaged Cardentify catalogue', () => {
  it('includes every card and image variant from the source snapshot, with local assets', () => {
    const provenance = JSON.parse(
      readFileSync(resolve('public/card-art/cardentify/provenance.json'), 'utf8')
    )
    const expected = provenance.records.flatMap(
      (card: { id: number; images: { asset_id: number }[] }) =>
        card.images.map((image) => `cardentify:${card.id}:${image.asset_id}`)
    )
    expect(
      CARD_ARTWORK.filter((art) => art.id.startsWith('cardentify:'))
        .map((art) => art.id)
        .sort()
    ).toEqual(expected.sort())
    expect(new Set(expected).size).toBe(
      CARD_ARTWORK.filter((art) => art.id.startsWith('cardentify:')).length
    )
    for (const art of CARD_ARTWORK.filter((art) => art.id.startsWith('cardentify:'))) {
      expect(existsSync(resolve('public/card-art/cardentify', art.file)), art.id).toBe(true)
      expect(cardArtworkUrl(art)).toMatch(/^\/card-art\/cardentify\//)
    }
  })

  it('searches bilingual issuer and region names and combines filters without dropping variants', () => {
    expect(filterCardArtwork('')).toHaveLength(CARD_ARTWORK.length)
    expect(filterCardArtwork('中国')).not.toHaveLength(0)
    expect(filterCardArtwork('Hong Kong')).not.toHaveLength(0)
    const matches = filterCardArtwork('visa', 'HK', 'VISA')
    expect(matches.length).toBeGreaterThan(0)
    expect(matches.every((art) => art.country === 'HK' && art.network === 'VISA')).toBe(true)
    expect(filterCardArtwork('not-a-real-card-xyz')).toEqual([])
  })
})

describe('Account card artwork', () => {
  it.each(['front', 'back'] as const)(
    'keeps %s effects mounted when switching between artwork-only and account details',
    (side) => {
      const view = (artworkOnly: boolean, frozen: boolean) => (
        <AccountCardFace
          account={account}
          surface="vestry"
          side={side}
          artworkOnly={artworkOnly}
          frozen={frozen}
          overlay={<div data-testid="card-reflection" />}
        />
      )
      const { container, rerender } = render(view(false, false))
      const reflection = screen.getByTestId('card-reflection')
      const frost = container.querySelector('[data-card-frozen]')
      const artwork = container.querySelector('.account-card-art-image')
      expect(frost).toHaveAttribute('data-card-frozen', 'false')

      rerender(view(true, true))
      expect(screen.getByTestId('card-reflection')).toBe(reflection)
      expect(container.querySelector('[data-card-frozen]')).toBe(frost)
      expect(frost).toHaveAttribute('data-card-frozen', 'true')
      expect(container.querySelector('.account-card-art-image')).toBe(artwork)
      expect(container.querySelector('.account-card-art-shade')).toBeNull()
      expect(container.textContent).not.toContain('1234')
      if (side === 'back') {
        expect(container.querySelector('.account-card-back-stripe')).not.toBeNull()
      }

      rerender(view(false, false))
      expect(screen.getByTestId('card-reflection')).toBe(reflection)
      expect(container.querySelector('[data-card-frozen]')).toBe(frost)
      expect(frost).toHaveAttribute('data-card-frozen', 'false')
      expect(container.textContent).toContain('1234')
    }
  )

  it.each(PAYMENT_CARD_ARTWORK)(
    'finds and saves $name from the permanent wallet gallery',
    async (art) => {
      expect(filterCardArtwork(art.name, 'CN')).toContainEqual(art)
      expect(filterCardArtwork(art.issuerEnglish)).toContainEqual(art)
      expect(existsSync(resolve('public/card-art/wallets', art.file))).toBe(true)
      expect(cardArtworkUrl(art)).toBe(`/card-art/wallets/${art.file}`)
      const user = userEvent.setup()
      const result = render(<AccountCardDesignControl accountId={account.id} />)
      await user.click(screen.getByRole('button', { name: 'Change card face' }))
      await user.type(screen.getByRole('searchbox'), art.issuerEnglish)
      await user.click(
        screen.getByRole('button', {
          name: `${art.name} · Custom design · CN`,
        })
      )
      expect(readAccountCardArt(account.id)).toBe(art.id)
      result.unmount()
      render(<AccountCardDesignControl accountId={account.id} />)
      await user.click(screen.getByRole('button', { name: 'Change card face' }))
      expect(
        screen.getByRole('button', {
          name: `${art.name} · Custom design · CN`,
        })
      ).toHaveAttribute('aria-pressed', 'true')
    }
  )

  it('uses Facets without a saved face, ignores retired colors, and restores it after Remove', async () => {
    localStorage.setItem(`vestry:account-card-color:${account.id}`, 'pine')
    const user = userEvent.setup()
    const { container } = render(
      <MemoryRouter>
        <AccountCardPresetPicker accountId={account.id} />
        <AccountCardDesignControl accountId={account.id} />
        <AccountCardFace account={account} surface="vestry" artworkOnly />
        <AccountCardFace account={account} />
        <AccountCardThumbnail account={account} />
      </MemoryRouter>
    )
    expect(screen.getByRole('button', { name: 'Facets card face' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(container.querySelector('[data-card-surface="vestry"]')).toHaveAttribute(
      'data-card-art',
      DEFAULT_CARD_ARTWORK.id
    )
    expect(
      container.querySelectorAll(`img[src="${cardArtworkUrl(DEFAULT_CARD_ARTWORK)}"]`)
    ).toHaveLength(4)
    expect(readAccountCardArt(account.id)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Cotton card face' }))
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('button', { name: 'Remove' }))
    expect(screen.getByRole('button', { name: 'Facets card face' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(container.querySelector('[data-card-surface="vestry"]')).toHaveAttribute(
      'data-card-art',
      DEFAULT_CARD_ARTWORK.id
    )
    expect(readAccountCardArt(account.id)).toBeNull()
  })

  it.each(['vestry:mist', 'vestry:letterhead'])('falls back for retired design %s', (id) => {
    localStorage.setItem(`vestry:account-card-art:${account.id}`, id)
    expect(readAccountCardArt(account.id)).toBeNull()
    expect(CARD_ARTWORK.some((art) => art.id === id)).toBe(false)
    const { container } = render(
      <>
        <AccountCardPresetPicker accountId={account.id} value={id} />
        <AccountCardThumbnail account={account} artId={id} />
      </>
    )
    expect(screen.getByRole('button', { name: 'Facets card face' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(container.querySelector('[data-card-thumbnail="vestry:facets"]')).toBeInTheDocument()
    act(() => setAccountCardArt(account.id, id))
    expect(localStorage.getItem(`vestry:account-card-art:${account.id}`)).toBeNull()
  })

  it('always includes all three Vestry designs in the gallery and searchable catalogue', async () => {
    expect(filterCardArtwork('Vestry')).toEqual(VESTRY_CARD_ARTWORK)
    expect(filterCardArtwork('').slice(0, 3)).toEqual(VESTRY_CARD_ARTWORK)
    expect(new Set(CARD_ARTWORK.map((art) => art.id)).size).toBe(CARD_ARTWORK.length)
    const user = userEvent.setup()
    render(<AccountCardArtPicker value={null} onChange={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    for (const art of VESTRY_CARD_ARTWORK) {
      const choice = screen.getByRole('button', {
        name: `${art.name} · Vestry ·`,
      })
      expect(choice).toHaveAttribute('aria-pressed', String(art.id === DEFAULT_CARD_ARTWORK.id))
    }
  })

  it('selects all three packaged Vestry faces, synchronizes consumers and persists by account', async () => {
    const user = userEvent.setup()
    const view = () => (
      <MemoryRouter>
        <AccountCardPresetPicker accountId={account.id} />
        <AccountCardFace account={account} surface="vestry" artworkOnly />
        <AccountCardThumbnail account={account} />
      </MemoryRouter>
    )
    const result = render(view())
    for (const art of VESTRY_CARD_ARTWORK) {
      const asset = readFileSync(resolve('public/card-art/vestry', art.file))
      expect(asset.subarray(1, 4).toString()).toBe('PNG')
      expect(asset[25]).toBe(6) // RGBA, retaining the transparent card corners.
      await user.click(screen.getByRole('button', { name: `${art.name} card face` }))
      expect(readAccountCardArt(account.id)).toBe(art.id)
      expect(readAccountCardArt('another-account')).toBeNull()
      expect(result.container.querySelector('[data-card-surface="vestry"]')).toHaveAttribute(
        'data-card-art',
        art.id
      )
      expect(result.container.querySelectorAll(`[data-card-thumbnail="${art.id}"]`)).toHaveLength(2)
      expect(
        screen
          .getAllByRole('button')
          .filter((button) => button.getAttribute('aria-pressed') === 'true')
      ).toHaveLength(1)
      expect(filterCardArtwork('', '', '', art.id)).toContainEqual(art)
    }
    result.unmount()
    render(view())
    expect(screen.getByRole('button', { name: 'Facets card face' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    act(() => setAccountCardArt(account.id, first.id))
    expect(
      screen
        .getAllByRole('button')
        .every((button) => button.getAttribute('aria-pressed') === 'false')
    ).toBe(true)
  })

  it('keeps the saved preset selected and reports a failed storage write', async () => {
    const user = userEvent.setup()
    setAccountCardArt(account.id, 'vestry:cotton')
    render(<AccountCardPresetPicker accountId={account.id} />)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('Full', 'QuotaExceededError')
    })
    await user.click(screen.getByRole('button', { name: 'Umber card face' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to save your card design')
    expect(readAccountCardArt(account.id)).toBe('vestry:cotton')
    expect(screen.getByRole('button', { name: 'Cotton card face' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
  })

  it('shows file drag feedback without flickering across children and resets when dragging leaves', async () => {
    const user = userEvent.setup()
    render(<AccountCardDesignControl accountId={account.id} />)
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('tab', { name: 'Upload' }))
    const zone = screen.getByRole('button', { name: 'Upload file' })
    const stack = zone.querySelector('[data-card-upload-stack]')
    expect(stack).toHaveAttribute('data-expanded', 'false')
    const transfer = { types: ['Files'], dropEffect: 'none' }
    fireEvent.dragEnter(zone, { dataTransfer: transfer })
    expect(zone).toHaveAttribute('data-dragging', 'true')
    expect(stack).toHaveAttribute('data-expanded', 'true')
    const label = screen.getByText('Drop image here')
    fireEvent.dragEnter(label, { dataTransfer: transfer })
    fireEvent.dragLeave(label)
    expect(zone).toHaveAttribute('data-dragging', 'true')
    fireEvent.dragOver(zone, { dataTransfer: transfer })
    expect(transfer.dropEffect).toBe('copy')
    fireEvent.dragLeave(zone)
    expect(zone).not.toHaveAttribute('data-dragging')
    expect(stack).toHaveAttribute('data-expanded', 'false')
    expect(screen.getByText(/Drag and drop your card image/)).toBeVisible()
    fireEvent.dragEnter(zone, { dataTransfer: { types: ['text/plain'] } })
    expect(zone).not.toHaveAttribute('data-dragging')
  })

  it('uploads a face, updates full cards and thumbnails, persists after remount and resets', async () => {
    const user = userEvent.setup()
    const { drawImage } = mockImageDecoding()
    const view = () => (
      <MemoryRouter>
        <AccountCardDesignControl accountId={account.id} />
        <AccountCardFace account={account} surface="vestry" />
        <AccountCardThumbnail account={account} />
      </MemoryRouter>
    )
    const result = render(view())
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    expect(screen.getByRole('tab', { name: 'Gallery' })).toHaveAttribute('aria-selected', 'true')
    await user.click(screen.getByRole('tab', { name: 'Upload' }))
    expect(screen.getByRole('button', { name: 'Upload file' })).toBeEnabled()
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument()
    await user.upload(
      screen.getByLabelText('Upload card face'),
      new File(['image'], 'My design.png', { type: 'image/png' })
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const id = readAccountCardArt(account.id)
    expect(id).toMatch(/^uploaded:/)
    expect(readAccountCardArt('another-account')).toBeNull()
    expect(drawImage).toHaveBeenCalledWith(expect.anything(), 0, 0, 1600, 1000)
    expect(result.container.querySelectorAll(`img[src="${uploadedImage}"]`)).toHaveLength(2)
    result.unmount()

    const remount = render(view())
    expect(readAccountCardArt(account.id)).toBe(id)
    expect(remount.container.querySelectorAll(`img[src="${uploadedImage}"]`)).toHaveLength(2)
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    expect(screen.getByRole('button', { name: 'My design · Your upload ·' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    await user.click(screen.getByRole('button', { name: 'Remove' }))
    expect(readAccountCardArt(account.id)).toBeNull()
    expect(remount.container.querySelector('[data-card-art]')).toHaveAttribute(
      'data-card-art',
      DEFAULT_CARD_ARTWORK.id
    )
  })

  it('preserves the current face when a selected file is unsupported or storage is full', async () => {
    const user = userEvent.setup({ applyAccept: false })
    mockImageDecoding()
    setAccountCardArt(account.id, first.id)
    render(<AccountCardDesignControl accountId={account.id} />)
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('tab', { name: 'Upload' }))
    const input = screen.getByLabelText('Upload card face')
    await user.upload(input, new File(['<svg/>'], 'card.svg', { type: 'image/svg+xml' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a PNG, JPG or WebP image.')
    expect(readAccountCardArt(account.id)).toBe(first.id)

    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('Full', 'QuotaExceededError')
    })
    await user.upload(input, new File(['image'], 'card.png', { type: 'image/png' }))
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('Unable to save your card image')
    )
    expect(readAccountCardArt(account.id)).toBe(first.id)
    expect(screen.getByRole('dialog')).toBeVisible()
  })

  it.each(['dismiss', 'switch tabs'])(
    'does not apply an upload after %s during image decoding',
    async (action) => {
      const user = userEvent.setup()
      const { images } = mockImageDecoding(false)
      setAccountCardArt(account.id, first.id)
      render(<AccountCardDesignControl accountId={account.id} />)
      await user.click(screen.getByRole('button', { name: 'Change card face' }))
      await user.click(screen.getByRole('tab', { name: 'Upload' }))
      await user.upload(
        screen.getByLabelText('Upload card face'),
        new File(['image'], 'card.png', { type: 'image/png' })
      )
      await waitFor(() => expect(images).toHaveLength(1))
      if (action === 'dismiss') await user.keyboard('{Escape}')
      else await user.click(screen.getByRole('tab', { name: 'Gallery' }))
      await act(async () => images[0].onload?.())
      expect(readAccountCardArt(account.id)).toBe(first.id)
      expect(
        Object.keys(localStorage).filter((key) => key.startsWith('vestry:uploaded-card-art:'))
      ).toEqual([])
    }
  )

  it('rejects broken images and removes a failed account selection upload', async () => {
    const { images } = mockImageDecoding(false)
    const pending = uploadCardArtwork(new File(['broken'], 'broken.png', { type: 'image/png' }))
    const rejected = expect(pending).rejects.toThrow('Unable to open this image')
    await waitFor(() => expect(images).toHaveLength(1))
    images[0].onerror?.()
    await rejected
    expect(findCardArtwork('uploaded:missing')).toBeUndefined()

    mockImageDecoding()
    const user = userEvent.setup()
    render(
      <AccountCardArtPicker
        value={first.id}
        onChange={() => {
          throw new Error('Selection could not be saved')
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('tab', { name: 'Upload' }))
    await user.upload(
      screen.getByLabelText('Upload card face'),
      new File(['image'], 'card.png', { type: 'image/png' })
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Selection could not be saved')
    expect(
      Object.keys(localStorage).filter((key) => key.startsWith('vestry:uploaded-card-art:'))
    ).toEqual([])
  })

  it.each(['paste', 'drop'])(
    'retains gallery search across tabs and uploads images via %s',
    async (method) => {
      const user = userEvent.setup()
      mockImageDecoding()
      render(<AccountCardDesignControl accountId={account.id} />)
      await user.click(screen.getByRole('button', { name: 'Change card face' }))
      await user.type(screen.getByRole('searchbox'), 'HSBC')
      await user.click(screen.getByRole('tab', { name: 'Upload' }))
      expect(screen.getByRole('tabpanel', { name: 'Upload' })).toBeVisible()
      expect(screen.queryByLabelText('Page')).not.toBeInTheDocument()
      await user.click(screen.getByRole('tab', { name: 'Gallery' }))
      expect(screen.getByRole('searchbox')).toHaveValue('HSBC')
      const file = new File(['image'], 'pasted.png', { type: 'image/png' })
      const sendFile = (target: Element) => {
        if (method === 'paste') fireEvent.paste(target, { clipboardData: { files: [file] } })
        else fireEvent.drop(target, { dataTransfer: { files: [file] } })
      }
      sendFile(screen.getByRole('tabpanel'))
      expect(readAccountCardArt(account.id)).toBeNull()
      await user.click(screen.getByRole('tab', { name: 'Upload' }))
      sendFile(screen.getByRole('button', { name: 'Upload file' }))
      await waitFor(() => expect(readAccountCardArt(account.id)).toMatch(/^uploaded:/))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    }
  )

  it('persists by account, synchronizes mounted faces, survives remount, and restores the original', () => {
    const view = () => (
      <MemoryRouter>
        <AccountCardFace account={account} surface="vestry" />
        <AccountCardFace account={account} />
        <AccountCardFace account={account} surface="vestry" side="back" />
      </MemoryRouter>
    )
    const result = render(view())
    act(() => setAccountCardArt(account.id, first.id))
    expect(result.container.querySelector('[data-card-art]')).toHaveAttribute(
      'data-card-art',
      first.id
    )
    expect(result.container.querySelectorAll(`img[src="${cardArtworkUrl(first)}"]`)).toHaveLength(2)
    expect(result.container.querySelector('[data-card-side="back"]')).not.toHaveAttribute(
      'data-card-art'
    )
    expect(readAccountCardArt('another-account')).toBeNull()
    result.unmount()
    const remount = render(view())
    expect(remount.container.querySelector('[data-card-art]')).toBeTruthy()
    act(() => setAccountCardArt(account.id, null))
    expect(remount.container.querySelector('[data-card-art]')).toHaveAttribute(
      'data-card-art',
      DEFAULT_CARD_ARTWORK.id
    )
    expect(localStorage.getItem(`vestry:account-card-art:${account.id}`)).toBeNull()
  })

  it('uses the original design for stale IDs or failed images without changing account details', () => {
    localStorage.setItem(`vestry:account-card-art:${account.id}`, 'missing-art')
    expect(readAccountCardArt(account.id)).toBeNull()
    expect(() => setAccountCardArt(account.id, 'missing-art')).toThrow('unavailable')
    setAccountCardArt(account.id, first.id)
    const { container } = render(<AccountCardFace account={account} surface="vestry" />)
    const image = container.querySelector('img.account-card-art-image')
    expect(image).toBeTruthy()
    fireEvent.error(image as Element)
    expect(container.querySelector('[data-card-art]')).toHaveAttribute(
      'data-card-art',
      DEFAULT_CARD_ARTWORK.id
    )
    const fallback = container.querySelector('img.account-card-art-image')
    expect(fallback).toHaveAttribute('src', cardArtworkUrl(DEFAULT_CARD_ARTWORK))
    fireEvent.error(fallback as Element)
    expect(container.querySelector('img.account-card-art-image')).toBeNull()
    expect(screen.getByText('My card')).toBeVisible()
    expect(screen.getByLabelText('-100.00 HKD')).toBeVisible()
  })

  it('responds to another window clearing preferences', () => {
    setAccountCardArt(account.id, first.id)
    const { container } = render(<AccountCardFace account={account} surface="vestry" />)
    act(() => {
      localStorage.clear()
      window.dispatchEvent(new StorageEvent('storage', { key: null }))
    })
    expect(container.querySelector('[data-card-art]')).toHaveAttribute(
      'data-card-art',
      DEFAULT_CARD_ARTWORK.id
    )
  })

  it('paginates the complete catalogue, searches, selects and resets through the picker', async () => {
    const user = userEvent.setup()
    render(<AccountCardDesignControl accountId={account.id} />)
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    expect(screen.getByLabelText('Page')).toHaveTextContent('Page 1 of')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByLabelText('Page')).toHaveTextContent('Page 2 of')
    await user.type(screen.getByRole('searchbox'), first.name)
    expect(screen.getByLabelText('Page')).toHaveTextContent('Page 1 of')
    await user.click(
      screen.getByRole('button', {
        name: `${first.name} · ${first.source} · ${first.country}`,
      })
    )
    expect(readAccountCardArt(account.id)).toBe(first.id)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('button', { name: 'Remove' }))
    expect(readAccountCardArt(account.id)).toBeNull()
  })

  it('keeps the picker open and reports storage errors rather than claiming a saved selection', async () => {
    const user = userEvent.setup()
    render(
      <AccountCardArtPicker
        value={first.id}
        onChange={() => {
          throw new Error('Storage unavailable')
        }}
      />
    )
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('button', { name: 'Remove' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Storage unavailable')
    expect(screen.getByRole('dialog')).toBeVisible()
  })

  it('combines the canonical selection menus with search, clears filters and keeps every variant reachable', async () => {
    const user = userEvent.setup()
    render(<AccountCardArtPicker value={null} onChange={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('button', { name: 'Filter card faces' }))
    await user.click(screen.getByRole('button', { name: 'Country or region' }))
    await user.click(screen.getByRole('button', { name: /^Hong Kong/ }))
    await user.click(screen.getByRole('button', { name: 'Card network' }))
    await user.click(screen.getByRole('button', { name: 'VISA', exact: true }))
    await user.type(screen.getByRole('searchbox'), 'HSBC')
    expect(screen.getAllByRole('button', { name: /HSBC.* · .* · HK/ })).toHaveLength(
      filterCardArtwork('HSBC', 'HK', 'VISA').length
    )
    await user.clear(screen.getByRole('searchbox'))
    await user.type(screen.getByRole('searchbox'), 'no-such-card-xyz')
    expect(screen.getByText('No cards found.')).toBeVisible()
    await user.clear(screen.getByRole('searchbox'))
    await user.click(screen.getByRole('button', { name: 'Filter card faces' }))
    await user.click(screen.getByRole('button', { name: 'Country or region' }))
    await user.click(screen.getByRole('button', { name: 'All regions', exact: true }))
    await user.click(screen.getByRole('button', { name: 'Card network' }))
    await user.click(screen.getByRole('button', { name: 'All networks', exact: true }))
    expect(screen.getByLabelText('Page')).toHaveTextContent(
      `Page 1 of ${Math.ceil(CARD_ARTWORK.length / 36)}`
    )
  })
})
