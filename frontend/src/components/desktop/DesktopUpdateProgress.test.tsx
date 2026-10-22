import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { DesktopUpdateStatus } from '@/types/vestry-desktop'
import { DesktopUpdateProgress } from './DesktopUpdateProgress'

describe('DesktopUpdateProgress', () => {
  const getUpdateStatus = vi.fn()
  const unsubscribe = vi.fn()
  let publish: ((status: DesktopUpdateStatus) => void) | undefined

  beforeEach(() => {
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

  it('shows the current download percentage and follows newer updater events', async () => {
    getUpdateStatus.mockResolvedValue({
      phase: 'downloading',
      sequence: 1,
      version: '0.1.66',
      percent: 18,
      transferred: 18,
      total: 100,
      bytesPerSecond: 5,
    })

    const { unmount } = render(<DesktopUpdateProgress />)

    expect(await screen.findByText('Downloading Vestry 0.1.66')).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '18')
    expect(screen.getByText('18%')).toBeInTheDocument()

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

    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '61')
    expect(screen.getByText('61%')).toBeInTheDocument()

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

    render(<DesktopUpdateProgress />)

    act(() => {
      publish?.({
        phase: 'downloading',
        sequence: 4,
        version: '0.1.66',
        percent: 72,
        transferred: 72,
        total: 100,
        bytesPerSecond: 5,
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

    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '72')
  })

  it('stays hidden when no update is downloading', async () => {
    getUpdateStatus.mockResolvedValue({ phase: 'idle', sequence: 0 })

    render(<DesktopUpdateProgress />)

    await act(async () => undefined)
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })
  it('only offers restart after native readiness and forwards the action', async () => {
    const installUpdate = vi.fn().mockResolvedValue(undefined)
    Object.assign(window.vestryDesktop!, { installUpdate })
    getUpdateStatus.mockResolvedValue({ phase: 'staging', sequence: 1, version: '1.1.0' })
    render(<DesktopUpdateProgress />)
    await act(async () => undefined)
    expect(screen.queryByRole('button', { name: 'Restart to Update' })).not.toBeInTheDocument()
    act(() => publish?.({ phase: 'ready', sequence: 2, version: '1.1.0' }))
    fireEvent.click(screen.getByRole('button', { name: 'Restart to Update' }))
    expect(installUpdate).toHaveBeenCalledOnce()
    act(() => publish?.({ phase: 'draining', sequence: 3, version: '1.1.0' }))
    expect(screen.queryByRole('button', { name: 'Restart to Update' })).not.toBeInTheDocument()
  })
})
