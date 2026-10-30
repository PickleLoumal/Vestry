import type {
  DesktopUpdateSettings,
  DesktopUpdateStatus,
  VestryDesktopApi,
} from '@/types/vestry-desktop'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { UpdateSettings } from './UpdateSettings'

let preferences: DesktopUpdateSettings
let listener: (status: DesktopUpdateStatus) => void
const unsubscribe = vi.fn()
const desktop = {
  getUpdatePreferences: vi.fn(),
  setUpdatePreferences: vi.fn(),
  getUpdateStatus: vi.fn(),
  onUpdateStatus: vi.fn(),
  checkForUpdates: vi.fn(),
  installUpdate: vi.fn(),
}

beforeEach(() => {
  vi.resetAllMocks()
  preferences = { supported: true, autoCheck: true, autoDownload: true, channel: 'stable' }
  desktop.getUpdatePreferences.mockImplementation(async () => preferences)
  desktop.setUpdatePreferences.mockImplementation(async (next) => {
    preferences = { ...next, supported: true }
    return preferences
  })
  desktop.getUpdateStatus.mockResolvedValue({ phase: 'idle', sequence: 0 })
  desktop.onUpdateStatus.mockImplementation((callback) => {
    listener = callback
    return unsubscribe
  })
  desktop.checkForUpdates.mockResolvedValue(undefined)
  desktop.installUpdate.mockResolvedValue(undefined)
  window.vestryDesktop = desktop as unknown as VestryDesktopApi
})

afterEach(() => {
  window.vestryDesktop = undefined
})

describe('UpdateSettings', () => {
  it('opens the native window for active downloads and ready updates without directly restarting', async () => {
    window.vestryDesktop = { ...desktop, nativeUpdateUI: true } as unknown as VestryDesktopApi
    desktop.getUpdateStatus.mockResolvedValue({
      phase: 'downloading',
      sequence: 1,
      version: '1.2.0',
      percent: 50,
    })
    render(<UpdateSettings />)
    const button = await screen.findByRole('button', { name: 'Show Update…' })
    await waitFor(() => expect(button).toBeEnabled())
    await userEvent.click(button)
    expect(desktop.checkForUpdates).toHaveBeenCalledOnce()
    act(() => listener({ phase: 'ready', sequence: 2, version: '1.2.0' }))
    await userEvent.click(button)
    expect(desktop.checkForUpdates).toHaveBeenCalledTimes(2)
    expect(desktop.installUpdate).not.toHaveBeenCalled()
  })

  it('reflects preferences changed by the native window and unsubscribes', async () => {
    let publish!: (value: DesktopUpdateSettings) => void
    const detach = vi.fn()
    window.vestryDesktop = {
      ...desktop,
      nativeUpdateUI: true,
      onUpdatePreferences: (callback: (value: DesktopUpdateSettings) => void) => {
        publish = callback
        return detach
      },
    } as unknown as VestryDesktopApi
    const view = render(<UpdateSettings />)
    const toggle = screen.getByRole('switch', { name: 'Automatically download updates' })
    await waitFor(() => expect(toggle).toBeEnabled())
    act(() => publish({ ...preferences, autoDownload: false }))
    expect(toggle).not.toBeChecked()
    view.unmount()
    expect(detach).toHaveBeenCalledOnce()
  })

  it('saves switches and channel and restores their committed values after remount', async () => {
    const user = userEvent.setup()
    const view = render(<UpdateSettings />)
    const autoCheck = await screen.findByRole('switch', { name: 'Automatically check for updates' })
    await waitFor(() => expect(autoCheck).toBeEnabled())
    expect(autoCheck).toBeChecked()
    await user.click(autoCheck)
    await user.click(screen.getByRole('switch', { name: 'Automatically download updates' }))
    await user.click(screen.getByRole('combobox', { name: 'Release channel' }))
    await user.click(screen.getByRole('button', { name: 'Beta', exact: true }))
    await waitFor(() =>
      expect(desktop.setUpdatePreferences).toHaveBeenLastCalledWith({
        autoCheck: false,
        autoDownload: false,
        channel: 'beta',
      })
    )
    view.unmount()
    expect(unsubscribe).toHaveBeenCalledOnce()
    render(<UpdateSettings />)
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'Release channel' })).toHaveTextContent('Beta')
    )
    expect(
      screen.getByRole('switch', { name: 'Automatically check for updates' })
    ).not.toBeChecked()
    expect(screen.getByRole('switch', { name: 'Automatically download updates' })).not.toBeChecked()
  })

  it('retains committed values and allows retry when saving fails', async () => {
    desktop.setUpdatePreferences.mockRejectedValueOnce(new Error('disk full'))
    render(<UpdateSettings />)
    const control = screen.getByRole('switch', { name: 'Automatically download updates' })
    await waitFor(() => expect(control).toBeEnabled())
    await userEvent.click(control)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not save')
    expect(control).toBeChecked()
    expect(control).toBeEnabled()
    await userEvent.click(control)
    await waitFor(() => expect(control).not.toBeChecked())
  })

  it('checks manually, offers a download, then locks the channel through installation', async () => {
    render(<UpdateSettings />)
    const button = screen.getByRole('button', { name: 'Check for updates' })
    await waitFor(() => expect(button).toBeEnabled())
    await userEvent.click(button)
    expect(desktop.checkForUpdates).toHaveBeenCalledOnce()
    act(() => listener({ phase: 'available', version: '1.1.0', sequence: 1 }))
    await userEvent.click(screen.getByRole('button', { name: 'Download update' }))
    expect(desktop.checkForUpdates).toHaveBeenCalledTimes(2)
    act(() => listener({ phase: 'staging', version: '1.1.0', sequence: 2 }))
    expect(screen.getByRole('combobox', { name: 'Release channel' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Preparing update…' })).toBeDisabled()
    act(() => listener({ phase: 'ready', version: '1.1.0', sequence: 3 }))
    await userEvent.click(screen.getByRole('button', { name: 'Restart to Update' }))
    expect(desktop.installUpdate).toHaveBeenCalledOnce()
    expect(screen.getByRole('combobox', { name: 'Release channel' })).toBeDisabled()
  })

  it('keeps a newer event when the initial status request resolves late', async () => {
    let resolveStatus!: (status: DesktopUpdateStatus) => void
    desktop.getUpdateStatus.mockReturnValue(
      new Promise((resolve) => {
        resolveStatus = resolve
      })
    )
    render(<UpdateSettings />)
    act(() =>
      listener({
        phase: 'downloading',
        sequence: 5,
        version: '1.1.0',
        percent: 10,
        transferred: 1,
        total: 10,
        bytesPerSecond: 1,
      })
    )
    await act(async () => resolveStatus({ phase: 'idle', sequence: 0 }))
    expect(screen.getByRole('button', { name: 'Downloading…' })).toBeDisabled()
  })

  it('allows retry after settings fail to load', async () => {
    desktop.getUpdatePreferences.mockRejectedValueOnce(new Error('offline'))
    render(<UpdateSettings />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load')
    await userEvent.click(screen.getByRole('button', { name: 'Retry update check' }))
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: 'Automatically check for updates' })).toBeEnabled()
    )
    expect(desktop.checkForUpdates).toHaveBeenCalledOnce()
  })

  it.each([
    ['development', 'Automatic updates are disabled in development builds.'],
    ['disabled', 'Automatic updates are disabled in this installation.'],
  ] as const)('explains %s without misidentifying an installed app', async (reason, message) => {
    preferences = { ...preferences, supported: false, unavailableReason: reason }
    render(<UpdateSettings />)
    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check for updates' })).toBeDisabled()
  })

  it('retries failed initialization in place and unlocks preferences after recovery', async () => {
    preferences = { ...preferences, supported: false, unavailableReason: 'initialization-failed' }
    desktop.getUpdateStatus.mockResolvedValue({ phase: 'failed', sequence: 1 })
    desktop.checkForUpdates
      .mockRejectedValueOnce(new Error('initialization failed'))
      .mockImplementationOnce(async () => {
        preferences = { ...preferences, supported: true, unavailableReason: undefined }
        listener({ phase: 'checking', sequence: 2 })
      })
    render(<UpdateSettings />)
    const retry = await screen.findByRole('button', { name: 'Retry update check' })
    expect(retry).toBeEnabled()
    await userEvent.click(retry)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not check')
    expect(retry).toBeEnabled()
    await userEvent.click(retry)
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: 'Automatically check for updates' })).toBeEnabled()
    )
    expect(screen.getByRole('button', { name: 'Checking…' })).toBeDisabled()
    expect(desktop.checkForUpdates).toHaveBeenCalledTimes(2)
  })

  it('reflects background initialization recovery while settings stay open', async () => {
    preferences = { ...preferences, supported: false, unavailableReason: 'initialization-failed' }
    desktop.getUpdateStatus.mockResolvedValue({ phase: 'failed', sequence: 1 })
    render(<UpdateSettings />)
    await screen.findByRole('button', { name: 'Retry update check' })
    preferences = { ...preferences, supported: true, unavailableReason: undefined }
    act(() => listener({ phase: 'idle', sequence: 2 }))
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: 'Automatically check for updates' })).toBeEnabled()
    )
    expect(screen.getByRole('button', { name: 'Check for updates' })).toBeEnabled()
  })

  it('hides desktop updates on the web', () => {
    window.vestryDesktop = undefined
    render(<UpdateSettings />)
    expect(screen.queryByRole('heading', { name: 'Updates' })).not.toBeInTheDocument()
  })
})
