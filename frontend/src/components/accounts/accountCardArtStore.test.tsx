import { act, renderHook } from '@testing-library/react'
import { useLayoutEffect } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { readAccountCardArt, setAccountCardArt, useAccountCardArt } from './accountCardArt'
import { readUploadedCardArtwork, removeUploadedCardArtwork } from './card-art/uploads'

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

it('keeps mounted snapshots in memory and notifies only the changed account', () => {
  const a = renderHook(() => useAccountCardArt('a'))
  const otherRender = vi.fn()
  const b = renderHook(() => {
    otherRender()
    return useAccountCardArt('b')
  })
  const reads = vi.spyOn(Storage.prototype, 'getItem')
  for (let index = 0; index < 100; index++) a.rerender()
  expect(reads).not.toHaveBeenCalled()
  otherRender.mockClear()
  act(() => setAccountCardArt('a', 'vestry:cotton'))
  expect(a.result.current).toBe('vestry:cotton')
  expect(b.result.current).toBeNull()
  expect(otherRender).not.toHaveBeenCalled()
  a.unmount()
  b.unmount()
  localStorage.setItem('vestry:account-card-art:a', 'vestry:umber')
  const remounted = renderHook(() => useAccountCardArt('a'))
  expect(remounted.result.current).toBe('vestry:umber')
})

it('closes the subscription gap and preserves selection on failed writes', () => {
  const view = renderHook(() => {
    useLayoutEffect(() => setAccountCardArt('gap', 'vestry:cotton'), [])
    return useAccountCardArt('gap')
  })
  expect(view.result.current).toBe('vestry:cotton')
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('full')
  })
  expect(() => setAccountCardArt('gap', 'vestry:umber')).toThrow('Unable to save')
  expect(view.result.current).toBe('vestry:cotton')
  expect(readAccountCardArt('gap')).toBe('vestry:cotton')
})

it('refreshes mounted accounts on cross-window changes and clear', () => {
  const view = renderHook(() => useAccountCardArt('cross'))
  act(() => {
    localStorage.setItem('vestry:account-card-art:cross', 'vestry:umber')
    window.dispatchEvent(new StorageEvent('storage', { key: 'vestry:account-card-art:cross' }))
  })
  expect(view.result.current).toBe('vestry:umber')
  act(() => {
    localStorage.clear()
    window.dispatchEvent(new StorageEvent('storage', { key: null }))
  })
  expect(view.result.current).toBeNull()
})

it('parses unchanged uploaded images once, observes replacement/removal and bounds retention', () => {
  const id = 'uploaded:cache-probe'
  const save = (id: string, name: string) =>
    localStorage.setItem(
      `vestry:uploaded-card-art:${id}`,
      JSON.stringify({
        id,
        name,
        image: `data:image/webp;base64,${'A'.repeat(512 * 1024)}`,
      })
    )
  save(id, 'first')
  const parse = vi.spyOn(JSON, 'parse')
  for (let index = 0; index < 100; index++) expect(readUploadedCardArtwork(id)?.name).toBe('first')
  expect(parse).toHaveBeenCalledTimes(1)
  save(id, 'second')
  expect(readUploadedCardArtwork(id)?.name).toBe('second')
  expect(parse).toHaveBeenCalledTimes(2)
  for (let index = 0; index < 8; index++) {
    const other = `uploaded:bounded-${index}`
    save(other, 'other')
    readUploadedCardArtwork(other)
  }
  parse.mockClear()
  expect(readUploadedCardArtwork(id)?.name).toBe('second')
  expect(parse).toHaveBeenCalledTimes(1)
  removeUploadedCardArtwork(id)
  expect(readUploadedCardArtwork(id)).toBeUndefined()
})
