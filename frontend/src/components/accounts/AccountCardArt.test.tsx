import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import type { AccountResponse } from '@/shared/api'
import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AccountCardArtPicker, AccountCardDesignControl } from './AccountCardArtPicker'
import { AccountCardFace } from './AccountCardFace'
import { readAccountCardArt, setAccountCardArt } from './accountCardArt'
import { CARD_ARTWORK, cardArtworkUrl, filterCardArtwork } from './card-art/catalogue'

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
const first = CARD_ARTWORK[0]

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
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
    expect(CARD_ARTWORK.map((art) => art.id).sort()).toEqual(expected.sort())
    expect(new Set(expected).size).toBe(CARD_ARTWORK.length)
    for (const art of CARD_ARTWORK) {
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
    expect(remount.container.querySelector('[data-card-art]')).toBeNull()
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
    expect(container.querySelector('[data-card-art]')).toBeNull()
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
    expect(container.querySelector('[data-card-art]')).toBeNull()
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
      screen.getByRole('button', { name: `${first.name} · ${first.source} · ${first.country}` })
    )
    expect(readAccountCardArt(account.id)).toBe(first.id)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Change card face' }))
    await user.click(screen.getByRole('button', { name: 'Reset' }))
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
    await user.click(screen.getByRole('button', { name: 'Reset' }))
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
