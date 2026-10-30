import { Toaster } from '@/components/ui/sonner'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { toast } from 'sonner'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { DesktopUpdateStatus } from '@/types/vestry-desktop'
import { DesktopUpdateProgress } from './DesktopUpdateProgress'

describe('DesktopUpdateProgress', () => {
  const getUpdateStatus = vi.fn()
  const unsubscribe = vi.fn()
  let publish: ((status: DesktopUpdateStatus) => void) | undefined

  beforeEach(() => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }))
    )
    getUpdateStatus.mockReset()
    unsubscribe.mockReset()
    publish = undefined
    window.vestryDesktop = {
      getUpdateStatus,
      onUpdateStatus: (callback) => {
        publish = callback
        return unsubscribe
      },
    } as never
  })

  afterEach(() => {
    toast.dismiss()
    vi.unstubAllGlobals()
  })

  it('leaves macOS update presentation to the native window without a duplicate toast', async () => {
    if (window.vestryDesktop) window.vestryDesktop.nativeUpdateUI = true
    getUpdateStatus.mockResolvedValue({ phase: 'ready', sequence: 1, version: '1.2.0' })
    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )
    await act(async () => undefined)
    expect(getUpdateStatus).not.toHaveBeenCalled()
    expect(document.querySelector('[data-sonner-toast]')).toBeNull()
  })

  it('keeps downloads and preparation silent until the update is ready', async () => {
    getUpdateStatus.mockResolvedValue({
      phase: 'downloading',
      sequence: 1,
      version: '0.1.66',
      percent: 18,
      transferred: 18,
      total: 100,
      bytesPerSecond: 5,
    })

    const { unmount } = render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )

    await act(async () => undefined)
    expect(document.querySelector('[data-sonner-toast]')).toBeNull()

    act(() => {
      publish?.({
        phase: 'downloading',
        sequence: 2,
        version: '0.1.66',
        percent: 61,
        transferred: 61,
        total: 100,
        bytesPerSecond: 5,
      })
    })

    expect(document.querySelector('[data-sonner-toast]')).toBeNull()
    act(() => publish?.({ phase: 'staging', sequence: 3, version: '0.1.66' }))
    expect(document.querySelector('[data-sonner-toast]')).toBeNull()
    act(() => publish?.({ phase: 'ready', sequence: 4, version: '0.1.66' }))
    expect(await screen.findByRole('button', { name: 'Install' })).toBeInTheDocument()

    unmount()
    expect(unsubscribe).toHaveBeenCalledOnce()
  })

  it('does not let a late snapshot overwrite a newer live event', async () => {
    let resolveSnapshot: ((status: DesktopUpdateStatus) => void) | undefined
    getUpdateStatus.mockImplementation(
      () =>
        new Promise<DesktopUpdateStatus>((resolve) => {
          resolveSnapshot = resolve
        })
    )

    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )

    act(() => {
      publish?.({
        phase: 'ready',
        sequence: 4,
        version: '0.1.66',
      })
    })

    await act(async () => {
      resolveSnapshot?.({
        phase: 'downloading',
        sequence: 3,
        version: '0.1.66',
        percent: 44,
        transferred: 44,
        total: 100,
        bytesPerSecond: 5,
      })
    })

    expect(await screen.findByRole('button', { name: 'Install' })).toBeInTheDocument()
  })

  it('stays hidden when no update is available', async () => {
    getUpdateStatus.mockResolvedValue({ phase: 'idle', sequence: 0 })

    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )

    await act(async () => undefined)
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })
  it('only offers restart after native readiness and forwards the action', async () => {
    const installUpdate = vi.fn().mockResolvedValue(undefined)
    Object.assign(window.vestryDesktop ?? {}, { installUpdate })
    getUpdateStatus.mockResolvedValue({ phase: 'staging', sequence: 1, version: '1.1.0' })
    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )
    await act(async () => undefined)
    expect(screen.queryByRole('button', { name: 'Install' })).not.toBeInTheDocument()
    act(() => publish?.({ phase: 'ready', sequence: 2, version: '1.1.0' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Install' }))
    expect(installUpdate).toHaveBeenCalledOnce()
    act(() => publish?.({ phase: 'draining', sequence: 3, version: '1.1.0' }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Install' })).not.toBeInTheDocument()
    )
  })

  it('shows Install and Later at bottom left and defers the same version without installing', async () => {
    const installUpdate = vi.fn()
    Object.assign(window.vestryDesktop ?? {}, { installUpdate })
    getUpdateStatus.mockResolvedValue({ phase: 'ready', sequence: 1, version: '1.1.0' })
    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )
    const later = await screen.findByRole('button', { name: 'Later' })
    const notification = later.closest('[data-sonner-toast]')
    expect(screen.getByText('New Version is available')).toBeInTheDocument()
    expect(notification?.querySelector('[data-description]')).toBeNull()
    expect(notification?.querySelector('[data-vestry-icon="gifts"]')).toHaveAttribute(
      'data-vestry-mode',
      'multicolor'
    )
    expect(later.closest('[data-sonner-toaster]')).toHaveAttribute('data-x-position', 'left')
    expect(later.closest('[data-sonner-toaster]')).toHaveAttribute('data-y-position', 'bottom')
    fireEvent.click(later)
    act(() => publish?.({ phase: 'ready', sequence: 2, version: '1.1.0' }))
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Install' })).not.toBeInTheDocument()
    )
    expect(installUpdate).not.toHaveBeenCalled()
    act(() => publish?.({ phase: 'ready', sequence: 3, version: '1.2.0' }))
    expect(await screen.findByRole('button', { name: 'Install' })).toBeInTheDocument()
  })

  it('downloads on Install and waits for native readiness before installing exactly once', async () => {
    const checkForUpdates = vi.fn().mockResolvedValue(undefined)
    const installUpdate = vi.fn().mockResolvedValue(undefined)
    Object.assign(window.vestryDesktop ?? {}, { checkForUpdates, installUpdate })
    getUpdateStatus.mockResolvedValue({ phase: 'available', sequence: 1, version: '1.1.0' })
    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )
    const install = await screen.findByRole('button', { name: 'Install' })
    fireEvent.click(install)
    fireEvent.click(install)
    expect(checkForUpdates).toHaveBeenCalledOnce()
    act(() => publish?.({ phase: 'staging', sequence: 2, version: '1.1.0' }))
    await waitFor(() => expect(document.querySelector('[data-sonner-toast]')).toBeNull())
    expect(installUpdate).not.toHaveBeenCalled()
    act(() => publish?.({ phase: 'ready', sequence: 3, version: '1.1.0' }))
    expect(installUpdate).toHaveBeenCalledOnce()
    act(() => publish?.({ phase: 'ready', sequence: 4, version: '1.1.0' }))
    expect(installUpdate).toHaveBeenCalledOnce()
  })

  it('Later keeps the same update silent through download preparation and readiness', async () => {
    const checkForUpdates = vi.fn().mockResolvedValue(undefined)
    const installUpdate = vi.fn()
    Object.assign(window.vestryDesktop ?? {}, { checkForUpdates, installUpdate })
    getUpdateStatus.mockResolvedValue({ phase: 'available', sequence: 1, version: '1.1.0' })
    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Later' }))
    act(() => publish?.({ phase: 'staging', sequence: 2, version: '1.1.0' }))
    await waitFor(() => expect(document.querySelector('[data-sonner-toast]')).toBeNull())
    act(() => publish?.({ phase: 'ready', sequence: 3, version: '1.1.0' }))
    expect(installUpdate).not.toHaveBeenCalled()
    expect(checkForUpdates).not.toHaveBeenCalled()
    expect(document.querySelector('[data-sonner-toast]')).toBeNull()
  })

  it('surfaces a rejected install instead of silently swallowing it', async () => {
    Object.assign(window.vestryDesktop ?? {}, {
      installUpdate: vi.fn().mockRejectedValue(new Error('busy')),
    })
    getUpdateStatus.mockResolvedValue({ phase: 'ready', sequence: 1, version: '1.1.0' })
    render(
      <>
        <Toaster />
        <DesktopUpdateProgress />
      </>
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Install' }))
    expect(await screen.findByText('Could not update Vestry')).toBeInTheDocument()
  })
})
