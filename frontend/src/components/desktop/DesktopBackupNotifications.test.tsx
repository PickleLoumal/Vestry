import type { DesktopBackupStatus } from '@/types/vestry-desktop'
import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const toast = vi.hoisted(() => ({
  loading: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  dismiss: vi.fn(),
}))
vi.mock('sonner', () => ({ toast }))
import { DesktopBackupNotifications } from './DesktopBackupNotifications'

describe('DesktopBackupNotifications', () => {
  let publish: (status: DesktopBackupStatus) => void
  const snapshot = vi.fn()
  const ack = vi.fn()
  const unsubscribe = vi.fn()
  const running = (sequence = 1): Exclude<DesktopBackupStatus, { phase: 'idle' }> => ({
    phase: 'running',
    mode: 'restore',
    operationId: 'restore-1',
    sequence,
    stage: 'safety-snapshot',
    filename: 'data.vestrybackup',
  })
  beforeEach(() => {
    vi.clearAllMocks()
    snapshot.mockResolvedValue({ phase: 'idle', sequence: 0 })
    ack.mockResolvedValue(undefined)
    window.vestryDesktop = {
      getBackupStatus: snapshot,
      acknowledgeBackupStatus: ack,
      onBackupStatus: (callback: typeof publish) => {
        publish = callback
        return unsubscribe
      },
    } as never
  })

  it('rehydrates progress after reload, then replaces the same toast with completion', async () => {
    snapshot.mockResolvedValue(running())
    const { unmount } = render(<DesktopBackupNotifications />)
    await act(async () => undefined)
    expect(toast.loading).toHaveBeenCalledWith(
      'Restoring backup',
      expect.objectContaining({
        id: 'desktop-backup-restore-1',
        description: 'Creating safety snapshot · data.vestrybackup',
        duration: Number.POSITIVE_INFINITY,
        dismissible: false,
      })
    )
    act(() => publish({ ...running(2), phase: 'completed' }))
    expect(toast.success).toHaveBeenCalledWith(
      'Backup restored',
      expect.objectContaining({
        id: 'desktop-backup-restore-1',
        duration: 3000,
        dismissible: true,
      })
    )
    expect(ack).toHaveBeenCalledWith('restore-1')
    unmount()
    expect(unsubscribe).toHaveBeenCalledOnce()
    expect(toast.dismiss).not.toHaveBeenCalled()
  })

  it('ignores a stale snapshot and duplicate events after a live failure', async () => {
    let resolve: (status: DesktopBackupStatus) => void = () => undefined
    snapshot.mockImplementation(
      () =>
        new Promise<DesktopBackupStatus>((finish) => {
          resolve = finish
        })
    )
    render(<DesktopBackupNotifications />)
    const failure: DesktopBackupStatus = {
      ...running(3),
      phase: 'failed',
      error: 'Incorrect passphrase',
    }
    act(() => {
      publish(failure)
      publish(failure)
    })
    await act(async () => resolve(running(1)))
    expect(toast.loading).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalledOnce()
    expect(toast.error).toHaveBeenCalledWith(
      'Could not restore backup',
      expect.objectContaining({
        description: 'Incorrect passphrase',
        duration: 8000,
      })
    )
  })

  it('dismisses cancelled exports and acknowledges the terminal snapshot', async () => {
    snapshot.mockResolvedValue({ ...running(), mode: 'export', phase: 'cancelled' })
    render(<DesktopBackupNotifications />)
    await act(async () => undefined)
    expect(toast.dismiss).toHaveBeenCalledWith('desktop-backup-restore-1')
    expect(ack).toHaveBeenCalledOnce()
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('reports a completed export recovered from main after renderer loss', async () => {
    snapshot.mockResolvedValue({ ...running(), mode: 'export', phase: 'completed' })
    render(<DesktopBackupNotifications />)
    await act(async () => undefined)
    expect(toast.success).toHaveBeenCalledWith(
      'Encrypted backup exported',
      expect.objectContaining({
        description: 'data.vestrybackup',
      })
    )
  })
})
