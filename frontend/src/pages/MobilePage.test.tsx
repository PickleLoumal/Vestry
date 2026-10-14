import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ fetch: vi.fn(), desktop: true }))
vi.mock('@/shared/api/generated/endpoints/device-sync/device-sync', () => ({
  pairingQrSyncPairingQrPost: mocks.fetch,
}))
vi.mock('@/shared/api/runtime', () => ({ isLocalAppMode: () => mocks.desktop }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'owner' } }) }))
import MobilePage from './MobilePage'

beforeEach(() => {
  mocks.fetch.mockReset()
  mocks.desktop = true
  URL.createObjectURL = vi.fn(() => 'blob:pairing')
  URL.revokeObjectURL = vi.fn()
})

it('shows the binding QR on entry and releases it when leaving', async () => {
  mocks.fetch.mockResolvedValue(new Blob(['png'], { type: 'image/png' }))
  const { unmount } = render(<MobilePage />)
  expect(await screen.findByRole('img', { name: /Scan this QR code/ })).toHaveAttribute(
    'src',
    'blob:pairing'
  )
  expect(mocks.fetch).toHaveBeenCalledWith({ signal: expect.any(AbortSignal) })
  unmount()
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:pairing')
})

it('allows retry after a failed pairing request', async () => {
  mocks.fetch
    .mockRejectedValueOnce(new Error('unavailable'))
    .mockResolvedValueOnce(new Blob(['png']))
  render(<MobilePage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Try again' }))
  await waitFor(() =>
    expect(screen.getByRole('img', { name: /Scan this QR code/ })).toBeInTheDocument()
  )
  expect(mocks.fetch).toHaveBeenCalledTimes(2)
})

it('does not issue a binding from the hosted app', () => {
  mocks.desktop = false
  render(<MobilePage />)
  expect(screen.getByText(/Open this page in the Vestry desktop/)).toBeInTheDocument()
  expect(mocks.fetch).not.toHaveBeenCalled()
})
